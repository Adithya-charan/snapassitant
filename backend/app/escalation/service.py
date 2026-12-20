"""Escalation lifecycle: create -> notify -> ring agents -> atomic accept -> LiveKit room -> end."""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import (Agent, AgentAvailability, Call, CallbackRequest, Conversation, Escalation, Issue,
                           SupportTicket, User)
from app.integrations import livekit as lkint
from app.integrations import n8n
from app.services import summary as summary_svc

log = logging.getLogger("resolveiq.escalation")
RING_SECONDS = 120
HEARTBEAT_FRESH_SECONDS = 90


def now() -> datetime:
    return datetime.now(timezone.utc)


def available_agents(db: Session) -> list[Agent]:
    cutoff = now() - timedelta(seconds=HEARTBEAT_FRESH_SECONDS)
    rows = db.scalars(select(Agent).join(AgentAvailability, AgentAvailability.agent_id == Agent.id)
                      .where(AgentAvailability.status == "available", AgentAvailability.last_heartbeat >= cutoff)).all()
    out = []
    for a in rows:
        active = len(db.scalars(select(Call).join(Escalation, Call.escalation_id == Escalation.id)
                                .where(Escalation.accepted_by_agent_id == a.id, Call.status.in_(["ringing", "active"]))).all())
        if active < a.max_concurrent:
            out.append(a)
    return out


def expire_stale(db: Session) -> None:
    db.execute(update(Escalation).where(Escalation.status == "pending", Escalation.expires_at < now()).values(status="expired"))


def create(db: Session, conv: Conversation, reason: str, *, video: bool = False, extra: list[str] | None = None,
           title: str | None = None, category: str | None = None) -> tuple[Escalation, bool]:
    """Returns (escalation, agent_available). Idempotent: reuses an open escalation for the conversation."""
    expire_stale(db)
    existing = db.scalar(select(Escalation).where(Escalation.conversation_id == conv.id,
                                                  Escalation.status.in_(["pending", "accepted"])))
    if existing:
        return existing, bool(available_agents(db))
    issue = db.get(Issue, conv.current_issue_id) if conv.current_issue_id else db.scalar(
        select(Issue).where(Issue.conversation_id == conv.id).order_by(Issue.created_at.desc()))
    summ = summary_svc.build(db, conv, issue, reason, extra)
    student = db.get(User, conv.student_id)
    ticket = db.scalar(select(SupportTicket).where(SupportTicket.conversation_id == conv.id,
                                                   SupportTicket.status.in_(["open", "in_progress", "waiting_student"])))
    if not ticket:
        ticket = SupportTicket(student_id=conv.student_id, conversation_id=conv.id, issue_id=issue.id if issue else None,
                               title=(title or (issue.title if issue else None) or "Support request")[:200],
                               category=category or (issue.category if issue else None),
                               priority="high" if reason in ("sensitive", "repeated_failures", "playbook_exhausted", "incident_service_wide") else "normal",
                               status="open", sla_due_at=now() + timedelta(hours=24))
        db.add(ticket)
        db.flush()
    esc = Escalation(conversation_id=conv.id, ticket_id=ticket.id, summary_id=summ.id, reason=reason, status="pending",
                     requested_at=now(), expires_at=now() + timedelta(seconds=RING_SECONDS), video_requested=video)
    db.add(esc)
    conv.status = "escalated"
    db.flush()
    online = bool(available_agents(db))
    n8n.notify(db, "escalation.created", {"escalation_id": str(esc.id), "ticket_id": str(ticket.id), "student": student.name,
                                          "reason": reason, "category": ticket.category, "agents_available": online,
                                          "summary": summ.summary})
    return esc, online


def call_transport() -> str:
    """"webrtc" (default): the support request is accepted for text + browser-to-browser voice. "livekit": the earlier room-based path."""
    return get_settings().call_transport


def claim(db: Session, esc_id: uuid.UUID, agent: Agent) -> Escalation | None:
    """Atomic: only one agent can flip pending -> accepted. The existing conversation becomes human-assisted; nothing is copied."""
    res = db.execute(update(Escalation).where(Escalation.id == esc_id, Escalation.status == "pending",
                                              Escalation.expires_at >= now())
                     .values(status="accepted", accepted_by_agent_id=agent.id).returning(Escalation.id))
    if res.first() is None:
        db.rollback()
        return None
    esc = db.get(Escalation, esc_id)
    ticket = db.get(SupportTicket, esc.ticket_id) if esc.ticket_id else None
    if ticket:
        ticket.assigned_agent_id, ticket.status = agent.id, "in_progress"
    n8n.notify(db, "escalation.accepted", {"escalation_id": str(esc.id), "agent": agent.display_name})
    return esc


def accept(db: Session, esc_id: uuid.UUID, agent: Agent) -> Call | None:
    """Legacy LiveKit path (CALL_TRANSPORT=livekit): claim + create the room."""
    esc = claim(db, esc_id, agent)
    if esc is None:
        return None
    call = Call(escalation_id=esc.id, status="ringing", video=esc.video_requested)
    db.add(call)
    db.flush()
    call.livekit_room = lkint.room_name(call.id)
    try:
        lkint.create_room(call.livekit_room)
    except lkint.LiveKitNotConfigured:
        call.status = "failed"
        call.end_reason = "livekit_not_configured"
    except Exception as e:  # noqa: BLE001 - network/API errors must not lose the accept
        log.error("LiveKit room creation failed: %s", e)
        call.status, call.end_reason = "failed", "room_create_failed"
    avail = db.scalar(select(AgentAvailability).where(AgentAvailability.agent_id == agent.id))
    if avail:
        avail.status = "busy"
    return call


def decline(db: Session, esc: Escalation, agent: Agent) -> None:
    esc.declined_agent_ids = list({*(esc.declined_agent_ids or []), str(agent.id)})


def request_callback(db: Session, esc: Escalation, phone: str, preferred_time: str | None) -> CallbackRequest:
    cb = CallbackRequest(escalation_id=esc.id, phone=phone, preferred_time=preferred_time)
    db.add(cb)
    esc.status = "callback"
    if esc.ticket_id:
        t = db.get(SupportTicket, esc.ticket_id)
        t.status = "open"
        t.priority = "high"
    db.flush()
    n8n.notify(db, "callback.requested", {"escalation_id": str(esc.id), "ticket_id": str(esc.ticket_id), "preferred_time": preferred_time})
    return cb


def end_call(db: Session, call: Call, reason: str = "ended") -> None:
    if call.status in ("ended", "missed"):
        return
    call.status = "ended" if call.status == "active" else ("missed" if call.status == "ringing" else call.status)
    call.ended_at = now()
    call.end_reason = reason
    esc = db.get(Escalation, call.escalation_id)
    if esc and esc.accepted_by_agent_id:
        avail = db.scalar(select(AgentAvailability).where(AgentAvailability.agent_id == esc.accepted_by_agent_id))
        if avail and avail.status == "busy":
            avail.status = "available"
    if call.livekit_room and call.end_reason != "livekit_not_configured":
        try:
            lkint.delete_room(call.livekit_room)
        except Exception as e:  # noqa: BLE001
            log.warning("delete_room failed: %s", e)
    db.flush()
