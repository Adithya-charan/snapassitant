"""Typed messages exchanged between the harness agents. Every agent request/response is one of these models,
validated by Pydantic and recorded (as JSON) in agent_messages."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

Status3 = Literal["pass", "fail", "unknown"]


class CheckResult(BaseModel):
    name: str
    status: Status3
    facts: dict[str, Any] = Field(default_factory=dict)
    simulated: bool = False          # True when the fact comes from SIMULATED platform data


class Hypothesis(BaseModel):
    id: str
    label: str
    status: Literal["confirmed", "probable", "unverified", "rejected"]
    source: Literal["rules", "llm"] = "rules"
    because: list[str] = Field(default_factory=list)


class Subject(BaseModel):
    course_code: str | None = None
    lesson_id: str | None = None
    attempt_id: str | None = None
    job_id: str | None = None
    feature: str | None = None
    error_name: str | None = None
    path: str | None = None


class ContextRequest(BaseModel):
    incident_id: str


class IncidentContext(BaseModel):
    incident_id: str
    kind: str
    mode: str
    user_id: str
    student_name: str
    student_ref: str | None
    page: str | None
    activity: str | None
    subject: Subject
    timeline: list[dict]
    occurrences: int
    prior_attempts: list[dict]          # earlier fixes tried on THIS incident (never repeated without a new reason)
    failed_steps: list[str]             # from the chat troubleshooting ledger
    account: dict | None
    consents: dict


class DiagnoseRequest(BaseModel):
    context: IncidentContext
    browser: "BrowserEvidence | None" = None


class Diagnosis(BaseModel):
    hypotheses: list[Hypothesis]
    checks: list[CheckResult]
    confidence: Literal["confirmed", "probable", "unresolved"]
    scope: Literal["user_specific", "service_wide", "unknown"]
    root_cause: str | None
    conflicts: list[str] = Field(default_factory=list)


class KnowledgeRequest(BaseModel):
    query: str
    kind: str
    root_cause: str | None = None


class Citation(BaseModel):
    title: str
    section: str
    sample: bool
    score: float


class KnowledgeResult(BaseModel):
    grounded: bool
    guidance: str | None
    citations: list[Citation]
    confidence: float


class BrowserRequest(BaseModel):
    user_id: str
    incident_id: str
    lesson_id: str | None = None
    path: str | None = None
    screenshot: bool = False


class BrowserEvidence(BaseModel):
    available: bool
    reason: str | None = None
    url: str | None = None
    title: str | None = None
    headings: list[str] = Field(default_factory=list)
    buttons: list[str] = Field(default_factory=list)
    video: dict | None = None
    console_errors: list[str] = Field(default_factory=list)
    failed_requests: list[dict] = Field(default_factory=list)
    screenshot_id: str | None = None
    session_id: str | None = None
    actions: list[str] = Field(default_factory=list)


class ProposedAction(BaseModel):
    id: str
    tool: str
    label: str
    permission: Literal["read_only", "low_risk", "approval_required", "forbidden"]
    requires_approval: bool
    reason: str
    inputs: dict[str, Any] = Field(default_factory=dict)


class PlanRequest(BaseModel):
    context: IncidentContext
    diagnosis: Diagnosis
    knowledge: KnowledgeResult | None


class ActionPlan(BaseModel):
    actions: list[ProposedAction] = Field(default_factory=list)
    guidance: str | None = None
    escalate: bool = False
    reason: str


class ExecuteRequest(BaseModel):
    incident_id: str
    action: ProposedAction
    approved: bool
    actor: Literal["agent", "student", "staff"] = "agent"


class ActionResult(BaseModel):
    action_id: str
    tool: str
    status: Literal["ok", "denied", "error", "timeout", "awaiting_approval"]
    output: dict[str, Any] = Field(default_factory=dict)
    claims_success: bool = False       # what the tool SAYS; the Verification agent never trusts it


class VerifyRequest(BaseModel):
    context: IncidentContext
    diagnosis: Diagnosis
    result: ActionResult | None
    client_signal: str | None = None   # e.g. "mic_ok" / "api_ok" reported by the browser after the student acted
    browser: BrowserEvidence | None = None


class Verification(BaseModel):
    verdict: Literal["verified", "failed", "inconclusive"]
    checks: list[CheckResult]
    reasons: list[str]


class HandoverRequest(BaseModel):
    incident_id: str
    reason: str


class Handover(BaseModel):
    reason: str
    summary: str
    labelled_findings: list[dict]       # {"label": VERIFIED|INFERRED|ASSUMED, "text": ...}
    attempts: list[dict]
    suggested_next: str
    escalation_id: str | None = None
    ticket_id: str | None = None


DiagnoseRequest.model_rebuild()
VerifyRequest.model_rebuild()
