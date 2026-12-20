"""Shared helpers: object-level authorization and serializers."""
from __future__ import annotations

import uuid

from fastapi import Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Agent, Call, Conversation, Escalation, Issue, User
from app.db.session import get_db
from app.deps import current_user, require_roles
from app.escalation import service as esc_svc
from app.memory import ledger
from app.schemas.support import AttemptOut, EscalationOut, IssueOut


def staff(user: User = Depends(require_roles("agent", "admin"))) -> User:
    return user


def agent_for(db: Session, user: User) -> Agent:
    a = db.scalar(select(Agent).where(Agent.user_id == user.id))
    if not a:
        raise HTTPException(403, "No agent profile for this account")
    return a


def own_conversation(db: Session, conv_id: uuid.UUID, user: User) -> Conversation:
    conv = db.get(Conversation, conv_id)
    # 404 (not 403) so students cannot probe for other people's conversation ids
    if not conv or (user.role == "student" and conv.student_id != user.id):
        raise HTTPException(404, "Conversation not found")
    return conv


def issue_out(db: Session, issue: Issue | None) -> IssueOut | None:
    if not issue:
        return None
    return IssueOut(id=issue.id, category=issue.category, title=issue.title, status=issue.status,
                    frustration_level=issue.frustration_level,
                    attempts=[AttemptOut.model_validate(a) for a in ledger.attempts(db, issue)])


def escalation_out(db: Session, esc: Escalation | None, agents_available: bool | None = None) -> EscalationOut | None:
    if not esc:
        return None
    call = db.scalar(select(Call).where(Call.escalation_id == esc.id).order_by(Call.created_at.desc()))
    ag = db.get(Agent, esc.accepted_by_agent_id) if esc.accepted_by_agent_id else None
    return EscalationOut(agent_name=ag.display_name if ag else None, transport=esc_svc.call_transport(), id=esc.id, status=esc.status, reason=esc.reason, ticket_id=esc.ticket_id, expires_at=esc.expires_at,
                         agents_available=bool(esc_svc.available_agents(db)) if agents_available is None else agents_available,
                         call_id=call.id if call else None, call_status=call.status if call else None)
