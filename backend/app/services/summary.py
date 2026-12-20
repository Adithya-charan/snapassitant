"""Escalation brief built from STRUCTURED state (issue, ledger, account facts) - not free LLM prose,
so agents get reliable facts even with a small local model."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Conversation, ConversationSummary, Issue, User
from app.memory import ledger

REASONS = {
    "user_request": "Student asked for a human.",
    "sensitive": "Sensitive topic (refund, security or legal) - needs a person.",
    "no_kb_match": "No verified knowledge-base answer was found.",
    "ungrounded": "The assistant could not ground an answer in approved articles.",
    "playbook_exhausted": "Every documented troubleshooting step has been tried.",
    "repeated_failures": "Several suggested fixes failed.",
    "account_check_needed": "Needs a manual account-level check.",
    "system_error": "The assistant hit a technical problem.",
    "incident_unresolved": "An automatically detected problem could not be resolved or verified by the assistant.",
    "incident_service_wide": "An automatically detected problem appears service-wide.",
}


def build(db: Session, conv: Conversation, issue: Issue | None, reason: str, extra: list[str] | None = None) -> ConversationSummary:
    student = db.get(User, conv.student_id)
    lines = []
    problem = (issue.facts or {}).get("original_problem") if issue else None
    if problem or not extra:
        lines.append(f"{student.name} reports: {(problem or 'no specific problem stated yet').strip().rstrip('.!?')}.")
    else:
        lines.append(f"Automatically detected problem for {student.name} (the student did not have to report it).")
    if issue and issue.category:
        lines.append(f"Category: {issue.category.replace('_', ' ')}.")
    acct = (issue.facts or {}).get("account") if issue else None
    if acct:
        bits = []
        if acct.get("payment_status"):
            bits.append(f"payment {acct['payment_status']}" + (f" (INR {acct['amount_inr']})" if acct.get("amount_inr") else ""))
        if acct.get("access_status"):
            bits.append(f"course access {acct['access_status'].replace('_', ' ')}")
        lines.append("Platform data" + (" (SIMULATED)" if acct.get("simulated") else "") + ": " + ", ".join(bits) + ".")
    tried = []
    if issue:
        for a in ledger.attempts(db, issue):
            tried.append({"step_id": a.step_id, "step": a.step_text, "outcome": a.outcome, "reported_by_student": a.user_reported})
    failed = [t["step"] for t in tried if t["outcome"] == "failed"]
    if failed:
        lines.append("Already tried without success: " + "; ".join(failed) + ".")
    if issue and issue.frustration_level >= 1:
        lines.append("Student appears frustrated - acknowledge before troubleshooting.")
    lines.extend(extra or [])
    lines.append("Why escalated: " + REASONS.get(reason, reason))
    version = (db.scalar(select(ConversationSummary.version).where(ConversationSummary.conversation_id == conv.id)
                         .order_by(ConversationSummary.version.desc())) or 0) + 1
    row = ConversationSummary(conversation_id=conv.id, version=version, summary=" ".join(lines), tried_steps=tried,
                              escalation_reason=reason, generated_by_model="rules")
    db.add(row)
    db.flush()
    return row
