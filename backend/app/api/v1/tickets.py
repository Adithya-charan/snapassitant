import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.common import agent_for
from app.db.models import Agent, ConversationSummary, Message, SupportTicket, User
from app.db.session import get_db
from app.deps import current_user
from app.integrations import n8n
from app.schemas.support import NoteIn, TicketOut, TicketPatch

router = APIRouter(prefix="/tickets", tags=["tickets"])


def _out(db: Session, t: SupportTicket) -> TicketOut:
    stu = db.get(User, t.student_id)
    ag = db.get(Agent, t.assigned_agent_id) if t.assigned_agent_id else None
    return TicketOut(id=t.id, title=t.title, category=t.category, priority=t.priority, status=t.status, student_name=stu.name if stu else None,
                     assigned_agent=ag.display_name if ag else None, resolution_notes=t.resolution_notes, conversation_id=t.conversation_id,
                     created_at=t.created_at, updated_at=t.updated_at, sla_due_at=t.sla_due_at)


def _get(db: Session, tid: uuid.UUID, user: User) -> SupportTicket:
    t = db.get(SupportTicket, tid)
    if not t or (user.role == "student" and t.student_id != user.id):
        raise HTTPException(404, "Ticket not found")
    return t


@router.get("", response_model=list[TicketOut])
def list_tickets(status: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = select(SupportTicket).order_by(SupportTicket.created_at.desc()).limit(200)
    if user.role == "student":
        q = q.where(SupportTicket.student_id == user.id)
    if status:
        q = q.where(SupportTicket.status == status)
    return [_out(db, t) for t in db.scalars(q)]


@router.get("/{tid}", response_model=TicketOut)
def get_ticket(tid: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _out(db, _get(db, tid, user))


@router.patch("/{tid}", response_model=TicketOut)
def patch(tid: uuid.UUID, body: TicketPatch, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role == "student":
        raise HTTPException(403, "Only support staff can update tickets")
    t = _get(db, tid, user)
    if body.status:
        t.status = body.status
        if body.status in ("resolved", "closed") and not (t.resolution_notes or "").strip():
            raise HTTPException(422, "Add a resolution note before resolving or closing a ticket")
    if body.priority:
        t.priority = body.priority
    if not t.assigned_agent_id:
        t.assigned_agent_id = agent_for(db, user).id
    n8n.notify(db, "ticket.updated", {"ticket_id": str(t.id), "status": t.status, "priority": t.priority})
    db.commit()
    return _out(db, t)


@router.post("/{tid}/notes", response_model=TicketOut)
def add_note(tid: uuid.UUID, body: NoteIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role == "student":
        raise HTTPException(403, "Only support staff can add notes")
    t = _get(db, tid, user)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    t.resolution_notes = ((t.resolution_notes + "\n") if t.resolution_notes else "") + f"[{stamp} {user.name}] {body.note}"
    db.commit()
    return _out(db, t)


@router.get("/{tid}/transcript")
def transcript(tid: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Staff-only: the conversation behind a ticket plus the AI-generated summary, so callbacks never start from zero."""
    if user.role == "student":
        raise HTTPException(403, "Only support staff can view transcripts")
    t = _get(db, tid, user)
    if not t.conversation_id:
        return {"summary": None, "messages": []}
    msgs = db.scalars(select(Message).where(Message.conversation_id == t.conversation_id).order_by(Message.created_at)).all()
    summ = db.scalar(select(ConversationSummary).where(ConversationSummary.conversation_id == t.conversation_id).order_by(ConversationSummary.created_at.desc()))
    return {"summary": summ.summary if summ else None, "messages": [{"role": m.role, "content": m.content, "created_at": m.created_at} for m in msgs]}
