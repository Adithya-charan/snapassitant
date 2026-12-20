"""Incident storage rules: grouping, deduplication, reopening after a failed fix, notification cooldown."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Incident

TERMINAL = {"verified_resolved", "escalated", "dismissed"}
OPEN = {"detected", "investigating", "awaiting_approval", "awaiting_verification", "unresolved"}

STUDENT_TITLES = {
    "playback_failure": "Your lesson video isn't playing",
    "api_unreliable": "Some of the site isn't responding reliably",
    "auth_session": "Your sign-in session keeps expiring",
    "submission_stuck": "Your test submission hasn't finished",
    "job_stuck": "Your resume is taking too long to generate",
    "mic_permission": "We can't reach your microphone",
    "ai_unresponsive": "The AI assistant isn't responding",
    "js_exceptions": "A page is repeatedly hitting an error",
    "access_mismatch": "Your payment and course access don't match",
}


def now() -> datetime:
    return datetime.now(timezone.utc)


def add_evidence(inc: Incident, entry: dict, cap: int = 40) -> None:
    ev = list(inc.evidence or [])
    ev.append(entry)
    inc.evidence = ev[-cap:]
    if entry.get("trace_id"):
        tr = list(inc.trace_ids or [])
        if entry["trace_id"] not in tr:
            inc.trace_ids = (tr + [entry["trace_id"]])[-10:]


RELATED = {"playback_failure": {"access_mismatch"}, "access_mismatch": {"playback_failure"}}


def upsert(db: Session, *, user_id, session_id: str | None, kind: str, target: str, mode: str, page: str | None,
           activity: str | None, severity: str, evidence: dict, scenario: str | None = None,
           title: str | None = None) -> tuple[Incident, str]:
    """Returns (incident, how) with how in {created, merged, reopened, suppressed}."""
    s = get_settings()
    fp = f"{kind}:{target}"[:120]
    # Serialise per student+mode: two telemetry batches arriving together must not both create the "same" incident.
    db.execute(text("select pg_advisory_xact_lock(hashtext(:k))"), {"k": f"{user_id}:{mode}"})
    last = db.scalar(select(Incident).where(Incident.user_id == user_id, Incident.fingerprint == fp, Incident.mode == mode)
                     .order_by(Incident.created_at.desc()).limit(1))
    t = now()
    if last and last.status in OPEN:
        last.occurrences += 1
        last.last_seen = t
        add_evidence(last, evidence)
        return last, "merged"
    if last and last.status == "verified_resolved" and t - (last.updated_at or t) < timedelta(minutes=10):
        # The problem came back right after we claimed a fix: reopen, keep the history, mark the earlier fix as unreliable.
        last.status, last.notify_student, last.student_response = "detected", True, "none"
        last.notified_at = t
        last.occurrences += 1
        last.last_seen = t
        last.attempts = list(last.attempts or []) + [{"note": "Problem recurred after a verified fix; earlier fix is not trusted.", "recurred_after_fix": True, "at": t.isoformat()}]
        add_evidence(last, evidence)
        return last, "reopened"
    if last and last.status in TERMINAL and t - (last.updated_at or t) < timedelta(seconds=s.det_notify_cooldown_s):
        last.occurrences += 1
        last.last_seen = t
        add_evidence(last, evidence)
        return last, "suppressed"
    related = RELATED.get(kind)
    if related:      # same root cause seen through another lens (e.g. paid-but-locked state AND a denied playback): one incident, not two
        other = db.scalar(select(Incident).where(Incident.user_id == user_id, Incident.mode == mode, Incident.kind.in_(related), Incident.status.in_(OPEN))
                          .order_by(Incident.created_at.desc()).limit(1))
        if other:
            other.occurrences += 1
            other.last_seen = t
            add_evidence(other, evidence)
            if kind == "playback_failure" and page and "/learn/" in page:
                other.page = page                     # the lesson page is what the Browser Agent needs
                if other.status == "detected":        # student hasn't engaged yet: present it as the more specific problem
                    other.kind, other.fingerprint, other.title = kind, fp, title or STUDENT_TITLES.get(kind, kind)
            return other, "merged"
    inc = Incident(user_id=user_id, session_id=session_id, fingerprint=fp, kind=kind, title=title or STUDENT_TITLES.get(kind, kind),
                   mode=mode, status="detected", severity=severity, page=page, activity=activity, notify_student=True, notified_at=t,
                   first_seen=t, last_seen=t, evidence=[], hypotheses=[], actions=[], attempts=[], knowledge=[], trace_ids=[], scenario=scenario)
    add_evidence(inc, evidence)
    db.add(inc)
    db.flush()
    return inc, "created"
