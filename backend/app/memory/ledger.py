"""Structured troubleshooting state: issues + attempts ledger. Never rely on chat history alone."""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Conversation, Issue, TroubleshootingAttempt

# Which free-text mentions mean the student already did a known playbook step.
STEP_PATTERNS: dict[str, re.Pattern] = {k: re.compile(v, re.I) for k, v in {
    "access-relogin": r"log(ged)? ?(out|off)|logout|log ?in again|sign(ed)? ?(out|off)|re-?login|logged back in|logging out",
    "access-cache": r"cache|cookies|clear(ed)? (the )?(browser|history)",
    "access-refresh": r"refresh(ed)? (the )?(enrol|my courses)|refresh enrol|sync",
    "access-email-match": r"same email|different email|email (match|matches|is the same)|other email",
    "access-device": r"(other|another|different) (browser|device|phone|laptop)|on my (phone|mobile|laptop)|tried (on )?(chrome|firefox|edge|safari)",
    "login-check-creds": r"caps ?lock|correct password|right password|checked (my )?(email|password)",
    "login-reset": r"reset(ed)? (my )?password|forgot password|password reset",
    "login-private": r"incognito|private (window|mode|tab)",
    "login-lock": r"waited|wait(ed)? (for )?(15|fifteen)|account (is )?locked",
}.items()}
# incognito also counts for the cache step in the course-access playbook
STEP_PATTERNS["access-cache"] = re.compile(STEP_PATTERNS["access-cache"].pattern + r"|incognito|private (window|mode|tab)", re.I)

FAILED_OUTCOMES = {"failed"}


def get_active_issue(db: Session, conv: Conversation) -> Issue | None:
    if conv.current_issue_id:
        issue = db.get(Issue, conv.current_issue_id)
        if issue and issue.status in ("open", "troubleshooting"):
            return issue
    return None


def new_issue(db: Session, conv: Conversation, problem: str, category: str | None) -> Issue:
    issue = Issue(conversation_id=conv.id, student_id=conv.student_id, category=category, title=problem[:200],
                  status="open", facts={"original_problem": problem, "no_match_count": 0})
    db.add(issue)
    db.flush()
    conv.current_issue_id = issue.id
    return issue


def set_fact(issue: Issue, **kv) -> None:
    issue.facts = {**(issue.facts or {}), **kv}  # reassign so SQLAlchemy sees the JSON change


def attempts(db: Session, issue: Issue) -> list[TroubleshootingAttempt]:
    return list(db.scalars(select(TroubleshootingAttempt).where(TroubleshootingAttempt.issue_id == issue.id)
                           .order_by(TroubleshootingAttempt.created_at)))


def get_attempt(db: Session, issue: Issue, step_id: str) -> TroubleshootingAttempt | None:
    return db.scalar(select(TroubleshootingAttempt).where(TroubleshootingAttempt.issue_id == issue.id,
                                                          TroubleshootingAttempt.step_id == step_id))


def record(db: Session, issue: Issue, step_id: str, text: str, outcome: str, *, user_reported=False,
           chunk_id: str | None = None, message_id: uuid.UUID | None = None) -> TroubleshootingAttempt:
    a = get_attempt(db, issue, step_id)
    if a is None:
        a = TroubleshootingAttempt(issue_id=issue.id, step_id=step_id, step_text=text, outcome=outcome,
                                   user_reported=user_reported, source_chunk_id=uuid.UUID(chunk_id) if chunk_id else None,
                                   evidence_message_id=message_id)
        db.add(a)
    else:
        # A failure/success report always overrides "suggested"; never downgrade a failure to "suggested".
        if not (a.outcome in FAILED_OUTCOMES and outcome == "suggested"):
            a.outcome = outcome
        a.user_reported = a.user_reported or user_reported
        if message_id:
            a.evidence_message_id = message_id
    db.flush()
    return a


def failed_ids(db: Session, issue: Issue) -> set[str]:
    return {a.step_id for a in attempts(db, issue) if a.outcome == "failed"}


def tried_ids(db: Session, issue: Issue) -> set[str]:
    """Anything that must not be suggested again: failed, skipped, or already done by the student."""
    return {a.step_id for a in attempts(db, issue) if a.outcome in ("failed", "skipped") or a.user_reported}


def pending_suggestion(db: Session, issue: Issue) -> TroubleshootingAttempt | None:
    items = [a for a in attempts(db, issue) if a.outcome == "suggested"]
    return items[-1] if items else None


def mentioned_steps(text: str, candidate_step_ids: set[str]) -> list[str]:
    return [sid for sid in candidate_step_ids if sid in STEP_PATTERNS and STEP_PATTERNS[sid].search(text)]


def close(issue: Issue, status: str) -> None:
    issue.status = status
    if status == "resolved":
        issue.resolved_at = datetime.now(timezone.utc)
