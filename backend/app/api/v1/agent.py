import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.common import agent_for, escalation_out, issue_out, staff
from app.db.models import (Agent, Incident, AgentAvailability, Call, Conversation, ConversationSummary, Escalation, Issue, Message,
                           SimStudent, SupportTicket, User)
from app.core.rate_limit import limiter
from app.db.session import get_db
from app.escalation import service as esc_svc
from app.integrations import livekit as lkint
from app.rtc import service as rtc_svc
from app.rtc.hub import build_events, hub
from app.schemas.support import AvailabilityIn, MessageOut

router = APIRouter(prefix="/agent", tags=["agent"])


def _avail(db: Session, agent: Agent) -> AgentAvailability:
    a = db.scalar(select(AgentAvailability).where(AgentAvailability.agent_id == agent.id))
    if not a:
        a = AgentAvailability(agent_id=agent.id, status="offline")
        db.add(a)
        db.flush()
    return a


@router.put("/availability")
def set_availability(body: AvailabilityIn, user: User = Depends(staff), db: Session = Depends(get_db)):
    a = _avail(db, agent_for(db, user))
    a.status = body.status
    a.last_heartbeat = datetime.now(timezone.utc)
    db.commit()
    return {"status": a.status}


@router.post("/heartbeat")
def heartbeat(user: User = Depends(staff), db: Session = Depends(get_db)):
    a = _avail(db, agent_for(db, user))
    a.last_heartbeat = datetime.now(timezone.utc)
    db.commit()
    return {"status": a.status}


@router.get("/me")
def me(user: User = Depends(staff), db: Session = Depends(get_db)):
    ag = agent_for(db, user)
    a = _avail(db, ag)
    db.commit()
    return {"agent_id": str(ag.id), "display_name": ag.display_name, "status": a.status}


def _card(db: Session, esc: Escalation) -> dict:
    conv = db.get(Conversation, esc.conversation_id)
    student = db.get(User, conv.student_id)
    summ = db.get(ConversationSummary, esc.summary_id) if esc.summary_id else None
    ticket = db.get(SupportTicket, esc.ticket_id) if esc.ticket_id else None
    call = db.scalar(select(Call).where(Call.escalation_id == esc.id).order_by(Call.created_at.desc()))
    return {"escalation_id": str(esc.id), "status": esc.status, "reason": esc.reason, "student": {"id": str(student.id), "name": student.name,
            "ref": student.techsnap_student_ref}, "category": ticket.category if ticket else None, "ticket_id": str(esc.ticket_id) if esc.ticket_id else None,
            "summary": summ.summary if summ else None, "tried_steps": summ.tried_steps if summ else [], "requested_at": esc.requested_at,
            "expires_at": esc.expires_at, "video": esc.video_requested, "conversation_id": str(conv.id),
            "call_id": str(call.id) if call else None, "call_status": call.status if call else None,
            "accepted_by": str(esc.accepted_by_agent_id) if esc.accepted_by_agent_id else None}


@router.get("/queue")
def queue(user: User = Depends(staff), db: Session = Depends(get_db)):
    ag = agent_for(db, user)
    esc_svc.expire_stale(db)
    db.commit()
    pending = db.scalars(select(Escalation).where(Escalation.status == "pending").order_by(Escalation.requested_at)).all()
    pending = [e for e in pending if str(ag.id) not in (e.declined_agent_ids or [])]
    callbacks = db.scalars(select(Escalation).where(Escalation.status == "callback").order_by(Escalation.requested_at)).all()
    active = db.scalars(select(Escalation).where(Escalation.status == "accepted", Escalation.accepted_by_agent_id == ag.id)).all()
    return {"incoming": [_card(db, e) for e in pending], "callbacks": [_card(db, e) for e in callbacks],
            "active": [_card(db, e) for e in active if esc_svc.call_transport() == "webrtc" or
                       ((c := db.scalar(select(Call).where(Call.escalation_id == e.id).order_by(Call.created_at.desc()))) and c.status in ("ringing", "active", "failed"))]}


def _can_view(db: Session, esc: Escalation, ag: Agent, user: User) -> bool:
    return user.role == "admin" or esc.status in ("pending", "callback", "expired") or esc.accepted_by_agent_id == ag.id


@router.get("/escalations/{esc_id}/context")
def context(esc_id: uuid.UUID, user: User = Depends(staff), db: Session = Depends(get_db)):
    ag = agent_for(db, user)
    esc = db.get(Escalation, esc_id)
    if not esc or not _can_view(db, esc, ag, user):
        raise HTTPException(404, "Escalation not found")
    conv = db.get(Conversation, esc.conversation_id)
    issue = db.scalar(select(Issue).where(Issue.conversation_id == conv.id).order_by(Issue.created_at.desc()))
    msgs = db.scalars(select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at)).all()
    student = db.get(User, conv.student_id)
    sim = db.scalar(select(SimStudent).where(SimStudent.ref == student.techsnap_student_ref)) if student.techsnap_student_ref else None
    inc = db.scalar(select(Incident).where(Incident.escalation_id == esc.id).order_by(Incident.created_at.desc()))
    incident = None
    if inc:
        res = inc.resolution or {}
        incident = {"id": str(inc.id), "title": inc.title, "kind": inc.kind, "status": inc.status, "confidence": inc.confidence, "scope": inc.scope,
                    "mode": inc.mode, "simulated": inc.mode == "developer", "page": inc.page, "occurrences": inc.occurrences, "hypotheses": inc.hypotheses,
                    "evidence": (inc.evidence or [])[-12:], "attempts": inc.attempts, "actions": inc.actions, "knowledge": inc.knowledge,
                    "escalation_reason": res.get("escalation_reason"), "has_screenshot": any(e.get("screenshot_id") for e in inc.evidence or [])}
    live = rtc_svc.live_call(db, esc.id)
    return {**_card(db, esc), "student_online": hub.online(conv.student_id), "live_call_id": str(live.id) if live else None, "incident": incident, "messages": [MessageOut.model_validate(m) for m in msgs], "issue": issue_out(db, issue),
            "account_facts": (issue.facts or {}).get("account") if issue else None,
            "student_profile": {"name": student.name, "email": student.email, "language": student.language_pref,
                                "platform_record": "simulated" if sim else "none"}}


def notify_queue() -> None:
    hub.deliver_threadsafe([(u, {"type": "queue.changed"}) for u in hub.staff_online()])


def _human_joined(db: Session, esc: Escalation, ag: Agent) -> rtc_svc.Outbox:
    """Same conversation, same ticket: the support request simply moves from AI assistance to a person."""
    conv = db.get(Conversation, esc.conversation_id)
    conv.status = "human"
    m = Message(conversation_id=conv.id, role="system", meta={"escalation_id": str(esc.id), "event": "human_joined", "agent_name": ag.display_name},
                content=f"{ag.display_name} from support has joined. They can see this whole conversation, so you don't need to repeat anything.")
    db.add(m)
    db.flush()
    call, ob = rtc_svc.on_escalation_accepted(db, esc, ag)
    ob.messages.append((conv.id, MessageOut.model_validate(m).model_dump(mode="json")))
    return ob


@router.post("/escalations/{esc_id}/accept")
def accept(esc_id: uuid.UUID, user: User = Depends(staff), db: Session = Depends(get_db)):
    ag = agent_for(db, user)
    if esc_svc.call_transport() == "livekit":      # legacy room-based path
        call = esc_svc.accept(db, esc_id, ag)
        if call is None:
            raise HTTPException(409, "This request was already taken, expired or cancelled")
        db.commit()
        return {"call_id": str(call.id), "call_status": call.status, "end_reason": call.end_reason, "room": call.livekit_room}
    esc = esc_svc.claim(db, esc_id, ag)
    if esc is None:
        raise HTTPException(409, "This request was already taken, expired or cancelled")
    ob = _human_joined(db, esc, ag)
    db.commit()
    hub.deliver_threadsafe(build_events(db, ob))
    call = rtc_svc.live_call(db, esc.id)
    return {"escalation_id": str(esc.id), "status": esc.status, "transport": "webrtc", "call_id": str(call.id) if call else None,
            "call_status": call.status if call else None}


class AgentMessageIn(BaseModel):
    content: str = Field(min_length=1, max_length=4000)


def _mine(db: Session, esc_id: uuid.UUID, ag: Agent, user: User) -> Escalation:
    esc = db.get(Escalation, esc_id)
    if not esc or esc.status != "accepted" or (esc.accepted_by_agent_id != ag.id and user.role != "admin"):
        raise HTTPException(404, "No active request with that id assigned to you")
    return esc


@router.post("/escalations/{esc_id}/messages")
@limiter.limit("60/minute")
def send_message(request: Request, esc_id: uuid.UUID, body: AgentMessageIn, user: User = Depends(staff), db: Session = Depends(get_db)):
    """Human chat: works with or without a voice call, in the student's existing conversation."""
    ag = agent_for(db, user)
    esc = _mine(db, esc_id, ag, user)
    m = Message(conversation_id=esc.conversation_id, role="agent", content=body.content.strip(), meta={"agent_name": ag.display_name, "escalation_id": str(esc.id)})
    db.add(m)
    conv = db.get(Conversation, esc.conversation_id)
    conv.last_message_at = datetime.now(timezone.utc)
    db.flush()
    out = MessageOut.model_validate(m)
    ob = rtc_svc.Outbox(messages=[(conv.id, out.model_dump(mode="json"))])
    db.commit()
    hub.deliver_threadsafe(build_events(db, ob))
    return out


class ResolveIn(BaseModel):
    note: str = Field(min_length=5, max_length=2000)


@router.post("/escalations/{esc_id}/resolve")
def resolve(esc_id: uuid.UUID, body: ResolveIn, user: User = Depends(staff), db: Session = Depends(get_db)):
    """Ends human support for this case (not the conversation): ticket resolved with a note, AI assistance available again."""
    ag = agent_for(db, user)
    esc = _mine(db, esc_id, ag, user)
    conv = db.get(Conversation, esc.conversation_id)
    ob = rtc_svc.Outbox(queue_changed=True)
    live = rtc_svc.live_call(db, esc.id)
    if live and live.admin_user_id == user.id:
        _, ob2 = rtc_svc.end(db, user, live.id, "case_resolved")
        ob.calls += ob2.calls
        ob.messages += ob2.messages
    ticket = db.get(SupportTicket, esc.ticket_id) if esc.ticket_id else None
    if ticket:
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        ticket.resolution_notes = ((ticket.resolution_notes + "\n") if ticket.resolution_notes else "") + f"[{stamp} {user.name}] {body.note}"
        ticket.status = "resolved"
    esc.status = "resolved"
    conv.status = "open"
    m = Message(conversation_id=conv.id, role="system", meta={"escalation_id": str(esc.id), "event": "human_resolved"},
                content="The support agent marked this case resolved. If the problem comes back, just tell me and I'll pick up where we left off.")
    db.add(m)
    avail = db.scalar(select(AgentAvailability).where(AgentAvailability.agent_id == esc.accepted_by_agent_id))
    if avail and avail.status == "busy":
        avail.status = "available"
    db.flush()
    ob.messages.append((conv.id, MessageOut.model_validate(m).model_dump(mode="json")))
    db.commit()
    hub.deliver_threadsafe(build_events(db, ob))
    return {"status": esc.status, "conversation_id": str(conv.id), "ticket_status": ticket.status if ticket else None}


class AssignIn(BaseModel):
    agent_id: uuid.UUID | None = None      # None = assign to me


@router.get("/agents")
def agents(user: User = Depends(staff), db: Session = Depends(get_db)):
    rows = db.execute(select(Agent, AgentAvailability).outerjoin(AgentAvailability, AgentAvailability.agent_id == Agent.id)).all()
    return [{"id": str(a.id), "name": a.display_name, "status": av.status if av else "offline", "you": a.user_id == user.id} for a, av in rows]


@router.post("/escalations/{esc_id}/assign")
def assign(esc_id: uuid.UUID, body: AssignIn, user: User = Depends(staff), db: Session = Depends(get_db)):
    me = agent_for(db, user)
    target = db.get(Agent, body.agent_id) if body.agent_id else me
    if target is None:
        raise HTTPException(404, "Agent not found")
    if target.id != me.id and user.role != "admin":
        raise HTTPException(403, "Only an admin can assign a request to someone else")
    esc = db.get(Escalation, esc_id)
    if not esc:
        raise HTTPException(404, "Request not found")
    if esc.status == "pending":
        claimed = esc_svc.claim(db, esc_id, target)
        if claimed is None:
            raise HTTPException(409, "This request was already taken, expired or cancelled")
        ob = _human_joined(db, claimed, target)
    elif esc.status == "accepted":
        if esc.accepted_by_agent_id != me.id and user.role != "admin":
            raise HTTPException(403, "This request belongs to another agent")
        if rtc_svc.live_call(db, esc.id):
            raise HTTPException(409, "End the current voice call before reassigning")
        esc.accepted_by_agent_id = target.id
        ticket = db.get(SupportTicket, esc.ticket_id) if esc.ticket_id else None
        if ticket:
            ticket.assigned_agent_id = target.id
        m = Message(conversation_id=esc.conversation_id, role="system", meta={"escalation_id": str(esc.id), "agent_name": target.display_name, "event": "human_reassigned"},
                    content=f"This conversation was passed to {target.display_name} from support. They can see everything above.")
        db.add(m)
        db.flush()
        ob = rtc_svc.Outbox(queue_changed=True, messages=[(esc.conversation_id, MessageOut.model_validate(m).model_dump(mode="json"))])
    else:
        raise HTTPException(409, f"This request is {esc.status}")
    db.commit()
    hub.deliver_threadsafe(build_events(db, ob))
    return {"status": esc.status, "assigned_to": target.display_name}


@router.post("/escalations/{esc_id}/reject", status_code=204)
def reject(esc_id: uuid.UUID, user: User = Depends(staff), db: Session = Depends(get_db)):
    ag = agent_for(db, user)
    esc = db.get(Escalation, esc_id)
    if not esc or esc.status != "pending":
        raise HTTPException(409, "Nothing to decline")
    esc_svc.decline(db, esc, ag)
    db.commit()
    notify_queue()


@router.get("/calls")
def call_history(user: User = Depends(staff), db: Session = Depends(get_db)):
    ag = agent_for(db, user)
    q = select(Call, Escalation).join(Escalation, Call.escalation_id == Escalation.id).order_by(Call.created_at.desc()).limit(50)
    if user.role != "admin":
        q = q.where(Escalation.accepted_by_agent_id == ag.id)
    out = []
    for call, esc in db.execute(q):
        conv = db.get(Conversation, esc.conversation_id)
        stu = db.get(User, conv.student_id)
        secs = int((call.ended_at - call.started_at).total_seconds()) if call.started_at and call.ended_at else None
        out.append({"id": str(call.id), "student": stu.name, "status": call.status, "video": call.video, "created_at": call.created_at,
                    "duration_seconds": secs, "end_reason": call.end_reason, "ticket_id": str(esc.ticket_id) if esc.ticket_id else None,
                    "conversation_id": str(conv.id)})
    return out
