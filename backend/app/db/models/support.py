import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, IdMixin, TimestampMixin

FK_USER = "users.id"


class AgentAvailability(Base, IdMixin, TimestampMixin):
    __tablename__ = "agent_availability"

    agent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), unique=True)
    status: Mapped[str] = mapped_column(String(16), default="offline")  # available|busy|away|offline
    last_heartbeat: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Conversation(Base, IdMixin, TimestampMixin):
    __tablename__ = "conversations"

    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(FK_USER, ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(24), default="open")
    language: Mapped[str] = mapped_column(String(8), default="en")
    channel: Mapped[str] = mapped_column(String(16), default="text")
    current_issue_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("issues.id", ondelete="SET NULL", use_alter=True, name="fk_conv_issue")
    )
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    messages: Mapped[list["Message"]] = relationship(back_populates="conversation", cascade="all, delete-orphan")

    __table_args__ = (Index("ix_conv_student_last", "student_id", "last_message_at"),)


class Message(Base, IdMixin, TimestampMixin):
    __tablename__ = "messages"

    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(16))  # student|assistant|agent|system
    content: Mapped[str] = mapped_column(Text)
    lang: Mapped[str | None] = mapped_column(String(8))
    modality: Mapped[str] = mapped_column(String(8), default="text")
    sources: Mapped[list | None] = mapped_column(JSON)
    meta: Mapped[dict | None] = mapped_column(JSON)

    conversation: Mapped[Conversation] = relationship(back_populates="messages")

    __table_args__ = (Index("ix_msg_conv_created", "conversation_id", "created_at"),)


class Issue(Base, IdMixin, TimestampMixin):
    __tablename__ = "issues"

    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(FK_USER, ondelete="CASCADE"), index=True)
    category: Mapped[str | None] = mapped_column(String(64), index=True)
    title: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(24), default="open")
    facts: Mapped[dict] = mapped_column(JSON, default=dict)
    frustration_level: Mapped[int] = mapped_column(Integer, default=0)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TroubleshootingAttempt(Base, IdMixin, TimestampMixin):
    __tablename__ = "troubleshooting_attempts"

    issue_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("issues.id", ondelete="CASCADE"), index=True)
    step_id: Mapped[str] = mapped_column(String(64))
    step_text: Mapped[str] = mapped_column(Text)
    outcome: Mapped[str] = mapped_column(String(16), default="suggested")
    source_chunk_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("knowledge_chunks.id", ondelete="SET NULL"))
    evidence_message_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("messages.id", ondelete="SET NULL"))
    user_reported: Mapped[bool] = mapped_column(default=False)

    __table_args__ = (UniqueConstraint("issue_id", "step_id", name="uq_attempt_issue_step"),)


class ConversationSummary(Base, IdMixin, TimestampMixin):
    __tablename__ = "conversation_summaries"

    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    summary: Mapped[str] = mapped_column(Text)
    tried_steps: Mapped[list] = mapped_column(JSON, default=list)
    escalation_reason: Mapped[str | None] = mapped_column(String(64))
    generated_by_model: Mapped[str | None] = mapped_column(String(64))


class SupportTicket(Base, IdMixin, TimestampMixin):
    __tablename__ = "support_tickets"

    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(FK_USER, ondelete="RESTRICT"), index=True)
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("conversations.id", ondelete="SET NULL"))
    issue_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("issues.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(String(255))
    category: Mapped[str | None] = mapped_column(String(64), index=True)
    priority: Mapped[str] = mapped_column(String(16), default="normal")
    status: Mapped[str] = mapped_column(String(24), default="open", index=True)
    assigned_agent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"))
    resolution_notes: Mapped[str | None] = mapped_column(Text)
    sla_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Escalation(Base, IdMixin, TimestampMixin):
    __tablename__ = "escalations"

    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("support_tickets.id", ondelete="SET NULL"))
    summary_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("conversation_summaries.id", ondelete="SET NULL"))
    reason: Mapped[str] = mapped_column(String(48))
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accepted_by_agent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"))
    declined_agent_ids: Mapped[list] = mapped_column(JSON, default=list)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    video_requested: Mapped[bool] = mapped_column(default=False)


class Call(Base, IdMixin, TimestampMixin):
    __tablename__ = "calls"

    escalation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("escalations.id", ondelete="CASCADE"), index=True)
    livekit_room: Mapped[str | None] = mapped_column(String(128), unique=True)
    status: Mapped[str] = mapped_column(String(24), default="ringing")
    video: Mapped[bool] = mapped_column(default=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_reason: Mapped[str | None] = mapped_column(String(32))
    # --- WebRTC voice calls (transport="webrtc"); older LiveKit rows keep transport="livekit" ---
    transport: Mapped[str] = mapped_column(String(12), default="livekit", server_default="livekit")
    initiated_by: Mapped[str | None] = mapped_column(String(8))          # student | admin
    student_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey(FK_USER, ondelete="SET NULL"))
    admin_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey(FK_USER, ondelete="SET NULL"))
    state_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure_reason: Mapped[str | None] = mapped_column(String(48))
    duration_s: Mapped[int | None] = mapped_column(Integer)


class CallEvent(Base, IdMixin, TimestampMixin):
    """Audit trail of call lifecycle changes (no audio, no SDP, no ICE candidates: those are never stored)."""
    __tablename__ = "call_events"

    call_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("calls.id", ondelete="CASCADE"), index=True)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey(FK_USER, ondelete="SET NULL"))
    actor_role: Mapped[str] = mapped_column(String(10))                  # student | admin | system
    event: Mapped[str] = mapped_column(String(32))
    from_state: Mapped[str | None] = mapped_column(String(24))
    to_state: Mapped[str | None] = mapped_column(String(24))
    detail: Mapped[dict | None] = mapped_column(JSON)


class CallbackRequest(Base, IdMixin, TimestampMixin):
    __tablename__ = "callback_requests"

    escalation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("escalations.id", ondelete="CASCADE"), index=True)
    phone: Mapped[str] = mapped_column(String(32))
    preferred_time: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="requested")


class Feedback(Base, IdMixin, TimestampMixin):
    __tablename__ = "feedback"

    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    call_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("calls.id", ondelete="SET NULL"))
    rating: Mapped[int | None] = mapped_column(Integer)
    resolved: Mapped[bool | None] = mapped_column()
    comment: Mapped[str | None] = mapped_column(Text)


class WebhookDelivery(Base, IdMixin, TimestampMixin):
    __tablename__ = "webhook_deliveries"

    target: Mapped[str] = mapped_column(String(32))  # n8n|livekit
    event: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(32), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
