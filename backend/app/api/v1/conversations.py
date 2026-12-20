import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.common import escalation_out, issue_out, own_conversation
from app.monitoring.sanitize import clean_page_context
from app.core.rate_limit import limiter
from app.db.models import Conversation, ConversationSummary, Escalation, Feedback, Issue, Message, User
from app.db.session import get_db
from app.deps import current_user, require_roles
from app.escalation import service as esc_svc
from app.memory import ledger
from app.orchestrator.pipeline import handle_turn
from app.schemas.support import (ConversationDetail, ConversationOut, FeedbackIn, MessageIn, MessageOut, SendResult,
                                 StepOutcomeIn)

router = APIRouter(prefix="/conversations", tags=["conversations"])


def _summary_row(db: Session, conv: Conversation, user: User) -> ConversationOut:
    issue = db.get(Issue, conv.current_issue_id) if conv.current_issue_id else db.scalar(
        select(Issue).where(Issue.conversation_id == conv.id).order_by(Issue.created_at.desc()))
    first = db.scalar(select(Message.content).where(Message.conversation_id == conv.id, Message.role == "student").order_by(Message.created_at))
    esc = db.scalar(select(Escalation).where(Escalation.conversation_id == conv.id).order_by(Escalation.created_at.desc()))
    return ConversationOut(id=conv.id, status=conv.status, language=conv.language, created_at=conv.created_at,
                           last_message_at=conv.last_message_at, preview=(first or "")[:120] or None,
                           issue=issue_out(db, issue), escalation=escalation_out(db, esc))


@router.post("", response_model=ConversationOut, status_code=201)
def create(user: User = Depends(require_roles("student")), db: Session = Depends(get_db)):
    conv = Conversation(student_id=user.id, language=user.language_pref or "en")
    db.add(conv)
    db.commit()
    return _summary_row(db, conv, user)


@router.get("", response_model=list[ConversationOut])
def list_mine(user: User = Depends(require_roles("student")), db: Session = Depends(get_db)):
    rows = db.scalars(select(Conversation).where(Conversation.student_id == user.id)
                      .order_by(Conversation.last_message_at.desc().nulls_last(), Conversation.created_at.desc()).limit(50)).all()
    return [_summary_row(db, c, user) for c in rows]


@router.get("/{conv_id}", response_model=ConversationDetail)
def detail(conv_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    conv = own_conversation(db, conv_id, user)
    base = _summary_row(db, conv, user)
    msgs = db.scalars(select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at)).all()
    return ConversationDetail(**base.model_dump(), messages=[MessageOut.model_validate(m) for m in msgs])


def _human_turn(db: Session, conv: Conversation, user: User, content: str, modality: str) -> SendResult:
    """A person is handling this case: the student's message goes to them. The AI does not answer over a human."""
    from app.rtc import service as rtc_svc
    from app.rtc.hub import build_events, hub
    m = Message(conversation_id=conv.id, role="student", content=content, modality=modality, lang=conv.language)
    db.add(m)
    conv.last_message_at = datetime.now(timezone.utc)
    esc = db.scalar(select(Escalation).where(Escalation.conversation_id == conv.id, Escalation.status == "accepted"))
    db.flush()
    out = MessageOut.model_validate(m)
    ob = rtc_svc.Outbox(messages=[(conv.id, out.model_dump(mode="json"))])
    db.commit()
    hub.deliver_threadsafe(build_events(db, ob))
    return SendResult(messages=[out], decision="HUMAN", issue=None, escalation=escalation_out(db, esc) if esc else None)


def _do_send(db: Session, conv: Conversation, user: User, content: str, *, llm_role: str = "main", modality: str = "text",
             page_context: dict | None = None) -> SendResult:
    if conv.status == "closed":
        raise HTTPException(409, "This conversation is closed. Start a new one.")
    if conv.status == "human":
        return _human_turn(db, conv, user, content, modality)
    before = db.scalar(select(Message.created_at).where(Message.conversation_id == conv.id).order_by(Message.created_at.desc()).limit(1))
    reply = handle_turn(db, conv, user, content, llm_role=llm_role, modality=modality, selection=user.model_pref,
                        page_context=clean_page_context(page_context))
    escalation = None
    if reply.decision == "ESCALATE":
        esc, online = esc_svc.create(db, conv, reply.escalation_reason or "unknown")
        escalation = escalation_out(db, esc, online)
        note = ("A support agent is available and will be notified now." if online else
                "No agent is online right now. You can request a callback below, or keep chatting with me while we wait.")
        db.add(Message(conversation_id=conv.id, role="system", content=note, meta={"escalation_id": str(esc.id)}))
    db.commit()
    if escalation:
        from app.api.v1.agent import notify_queue
        notify_queue()
    q = select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at)
    if before:
        q = q.where(Message.created_at > before)
    new = db.scalars(q).all()
    issue = db.get(Issue, conv.current_issue_id) if conv.current_issue_id else db.scalar(
        select(Issue).where(Issue.conversation_id == conv.id).order_by(Issue.created_at.desc()))
    return SendResult(messages=[MessageOut.model_validate(m) for m in new], decision=reply.decision,
                      issue=issue_out(db, issue), escalation=escalation)


@router.post("/{conv_id}/messages", response_model=SendResult)
@limiter.limit("30/minute")
def send(request: Request, conv_id: uuid.UUID, body: MessageIn, user: User = Depends(require_roles("student")),
         db: Session = Depends(get_db)):
    return _do_send(db, own_conversation(db, conv_id, user), user, body.content, modality=body.modality,
                    page_context=body.page_context)


@router.post("/{conv_id}/steps/{step_id}/outcome", response_model=SendResult)
def step_outcome(conv_id: uuid.UUID, step_id: str, body: StepOutcomeIn, user: User = Depends(require_roles("student")),
                 db: Session = Depends(get_db)):
    """Button equivalent of 'it worked' / 'didn't work' - same code path as typed feedback."""
    conv = own_conversation(db, conv_id, user)
    issue = db.get(Issue, conv.current_issue_id) if conv.current_issue_id else None
    att = ledger.get_attempt(db, issue, step_id) if issue else None
    if not att:
        raise HTTPException(404, "Step not found for this conversation")
    text = {"succeeded": "That worked, thank you.", "failed": "That didn't work.", "skipped": "I can't do that step."}[body.outcome]
    if body.outcome == "skipped":
        ledger.record(db, issue, step_id, att.step_text, "skipped")
    return _do_send(db, conv, user, text)


@router.get("/{conv_id}/summary")
def summary(conv_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    conv = own_conversation(db, conv_id, user)
    row = db.scalar(select(ConversationSummary).where(ConversationSummary.conversation_id == conv.id).order_by(ConversationSummary.version.desc()))
    if not row:
        raise HTTPException(404, "No summary yet")
    return {"summary": row.summary, "tried_steps": row.tried_steps, "escalation_reason": row.escalation_reason, "version": row.version}


@router.post("/{conv_id}/feedback", status_code=204)
def feedback(conv_id: uuid.UUID, body: FeedbackIn, user: User = Depends(require_roles("student")), db: Session = Depends(get_db)):
    conv = own_conversation(db, conv_id, user)
    db.add(Feedback(conversation_id=conv.id, rating=body.rating, resolved=body.resolved, comment=body.comment))
    db.commit()
