import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class MessageIn(BaseModel):
    content: str = Field(min_length=1, max_length=2000)
    modality: Literal["text", "voice"] = "text"
    # Where the student is: {"feature": "lesson", "path": "/learn/...", "label": "..."} (sanitised server-side)
    page_context: dict | None = None


class MessageOut(BaseModel):
    id: uuid.UUID
    role: str
    content: str
    lang: str | None = None
    modality: str = "text"
    sources: list | None = None
    meta: dict | None = None
    created_at: datetime
    model_config = {"from_attributes": True}


class AttemptOut(BaseModel):
    step_id: str
    step_text: str
    outcome: str
    user_reported: bool
    model_config = {"from_attributes": True}


class IssueOut(BaseModel):
    id: uuid.UUID
    category: str | None
    title: str | None
    status: str
    frustration_level: int
    attempts: list[AttemptOut] = []


class EscalationOut(BaseModel):
    id: uuid.UUID
    status: str
    reason: str
    agents_available: bool = False
    call_id: uuid.UUID | None = None
    call_status: str | None = None
    ticket_id: uuid.UUID | None = None
    expires_at: datetime | None = None
    agent_name: str | None = None
    transport: str = "livekit"


class ConversationOut(BaseModel):
    id: uuid.UUID
    status: str
    language: str
    created_at: datetime
    last_message_at: datetime | None
    preview: str | None = None
    issue: IssueOut | None = None
    escalation: EscalationOut | None = None


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]


class SendResult(BaseModel):
    messages: list[MessageOut]
    decision: str
    issue: IssueOut | None
    escalation: EscalationOut | None


class StepOutcomeIn(BaseModel):
    outcome: Literal["succeeded", "failed", "skipped"]


class CallbackIn(BaseModel):
    phone: str = Field(min_length=7, max_length=20, pattern=r"^[0-9+\-\s()]+$")
    preferred_time: str | None = Field(default=None, max_length=64)


class HumanRequestIn(BaseModel):
    conversation_id: uuid.UUID
    video: bool = False


class FeedbackIn(BaseModel):
    rating: int | None = Field(default=None, ge=1, le=5)
    resolved: bool | None = None
    comment: str | None = Field(default=None, max_length=1000)


class TicketOut(BaseModel):
    id: uuid.UUID
    title: str
    category: str | None
    priority: str
    status: str
    student_name: str | None = None
    assigned_agent: str | None = None
    resolution_notes: str | None = None
    conversation_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
    sla_due_at: datetime | None = None


class TicketPatch(BaseModel):
    status: Literal["open", "in_progress", "waiting_student", "resolved", "closed"] | None = None
    priority: Literal["low", "normal", "high"] | None = None


class NoteIn(BaseModel):
    note: str = Field(min_length=1, max_length=2000)


class AvailabilityIn(BaseModel):
    status: Literal["available", "busy", "away", "offline"]
