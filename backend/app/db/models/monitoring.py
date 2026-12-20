"""Telemetry, incidents, agent traces, tool audit and browser sessions."""
import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TimestampMixin


class TelemetryEvent(Base, IdMixin):
    __tablename__ = "telemetry_events"

    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    session_id: Mapped[str] = mapped_column(String(64), index=True)
    mode: Mapped[str] = mapped_column(String(12), default="production", index=True)  # production | developer
    source: Mapped[str] = mapped_column(String(12), default="frontend")             # frontend | backend | sweeper | developer
    kind: Mapped[str] = mapped_column(String(48), index=True)
    severity: Mapped[str] = mapped_column(String(10), default="info")
    page: Mapped[str | None] = mapped_column(String(200), nullable=True)
    activity: Mapped[str | None] = mapped_column(String(64), nullable=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    trace_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    incident_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("incidents.id", ondelete="SET NULL"), nullable=True, index=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Incident(Base, IdMixin, TimestampMixin):
    __tablename__ = "incidents"

    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    session_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    fingerprint: Mapped[str] = mapped_column(String(120), index=True)
    kind: Mapped[str] = mapped_column(String(48), index=True)
    title: Mapped[str] = mapped_column(String(200))
    mode: Mapped[str] = mapped_column(String(12), default="production", index=True)
    # detected -> investigating -> awaiting_approval -> verified_resolved | escalated | dismissed | unresolved
    status: Mapped[str] = mapped_column(String(24), default="detected", index=True)
    confidence: Mapped[str] = mapped_column(String(12), default="unresolved")        # confirmed | probable | unresolved
    scope: Mapped[str] = mapped_column(String(16), default="unknown")                # user_specific | service_wide | unknown
    severity: Mapped[str] = mapped_column(String(10), default="warning")
    page: Mapped[str | None] = mapped_column(String(200), nullable=True)
    activity: Mapped[str | None] = mapped_column(String(64), nullable=True)
    occurrences: Mapped[int] = mapped_column(Integer, default=1)
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    notify_student: Mapped[bool] = mapped_column(default=False)
    student_response: Mapped[str] = mapped_column(String(12), default="none")        # none | consented | dismissed
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    hypotheses: Mapped[list] = mapped_column(JSON, default=list)
    evidence: Mapped[list] = mapped_column(JSON, default=list)
    actions: Mapped[list] = mapped_column(JSON, default=list)
    attempts: Mapped[list] = mapped_column(JSON, default=list)
    knowledge: Mapped[list] = mapped_column(JSON, default=list)
    resolution: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    trace_ids: Mapped[list] = mapped_column(JSON, default=list)
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True)
    escalation_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("escalations.id", ondelete="SET NULL"), nullable=True)
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("support_tickets.id", ondelete="SET NULL"), nullable=True)
    scenario: Mapped[str | None] = mapped_column(String(48), nullable=True)           # Developer Mode label only


class AgentRun(Base, IdMixin):
    __tablename__ = "agent_runs"

    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), index=True)
    phase: Mapped[str] = mapped_column(String(24))        # investigate | act | verify | escalate
    status: Mapped[str] = mapped_column(String(16), default="running")
    outcome: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AgentMessageRow(Base, IdMixin):
    __tablename__ = "agent_messages"

    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    sender: Mapped[str] = mapped_column(String(24))
    recipient: Mapped[str] = mapped_column(String(24))
    type: Mapped[str] = mapped_column(String(32))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ToolAudit(Base, IdMixin):
    __tablename__ = "tool_audit"

    incident_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), nullable=True, index=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    tool: Mapped[str] = mapped_column(String(48), index=True)
    permission: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20))        # ok | denied | error | timeout | awaiting_approval
    actor: Mapped[str] = mapped_column(String(16), default="agent")
    input: Mapped[dict] = mapped_column(JSON, default=dict)
    output: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    mode: Mapped[str] = mapped_column(String(12), default="production")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class BrowserSession(Base, IdMixin):
    """One consented, time-boxed diagnostic browser run, owned by one student."""
    __tablename__ = "browser_sessions"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    incident_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(12), default="open")   # open | closed | expired | failed
    consent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    actions: Mapped[list] = mapped_column(JSON, default=list)
    evidence: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    screenshot_path: Mapped[str | None] = mapped_column(String(300), nullable=True)
