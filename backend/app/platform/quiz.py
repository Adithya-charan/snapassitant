"""Durable, idempotent quiz submission, and the evidence needed to repair a failed one.

Why this module exists
  A mock-test submission used to be "set status = submitting, start a thread". If anything went wrong afterwards (the request
  failed, the database transaction was rolled back, the score came out wrong, the server restarted) the only trace was a row
  stuck in `submitting`. Now every submission:

    1. is logged the moment it is received (`submit_received`, own transaction), so the student's request survives any later failure;
    2. is accepted in ONE committed transaction that freezes the student's answers (`answers_snapshot` + SHA-256 `answers_hash`)
       and records the request's idempotency key, so a retry of the same request can never create a second submission;
    3. is graded from that frozen snapshot, never from anything that can still change, under a row lock;
    4. leaves an append-only trail in `quiz_submission_events` (the "backend log" the investigation reads);
    5. on any failure opens an incident through the SAME detector / incident store / supervisor as every other problem and
       starts the automatic investigation immediately.

  Recovery (`recover_*`) can only complete or re-run a submission the student already asked for, from the preserved snapshot.
  It never invents, edits or discards answers, never starts a new attempt, and anything that would overwrite existing data
  (a stored score, live answers) is either refused or approval-gated by the tool registry. See docs/QUIZ_RECOVERY.md.

Controlled faults (Developer Mode only)
  `TestAttempt.fault` arms ONE named fault on a throw-away fixture attempt. It fires only when DEVELOPER_MODE=true, the attempt is
  `simulated`, and the owner is a `@dev-fixture.example.com` account: a real student's submission can never be touched. The faults
  are real failures of the real code path (a rolled-back transaction, a half-applied write, an impossible score, a 503 after the
  request was stored), so detection, diagnosis, repair and verification all run against real database state.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Incident, QuizSubmissionEvent, TelemetryEvent, TestAttempt, User
from app.db.session import SessionLocal
from app.monitoring.sanitize import mask
from app.platform.catalog import TEST_BY_CODE

log = logging.getLogger(__name__)

DEV_DOMAIN = "@dev-fixture.example.com"
GRADING_SECONDS = 1.5            # small fixed delay so "submitting -> graded" is observable in the UI
MAX_LIST = 10
UNAVAILABLE_MSG = "The submission service is temporarily unavailable. Your answers are saved."
FAULTS = ("api_before_write", "api_after_intent", "db_commit", "partial_write", "score_error", "score_null")
RUN_INLINE = False               # tests / Developer Mode run investigations in the caller's thread so results are deterministic
OPEN_ATTEMPT_STATES = ("in_progress", "submitting", "failed")

_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_KEY_OK = re.compile(r"^[A-Za-z0-9_.:\-]{8,128}$")


def now() -> datetime:
    return datetime.now(timezone.utc)


class QuizFault(Exception):
    """A controlled, simulated failure raised from inside the real grading transaction (Developer Mode fixtures only)."""

    def __init__(self, name: str, persistent: bool, message: str):
        super().__init__(message)
        self.name, self.persistent = name, persistent


class SubmitError(Exception):
    def __init__(self, status: int, code: str, message: str, **extra):
        super().__init__(message)
        self.status, self.code, self.message, self.extra = status, code, message, extra


class RecoveryRefused(Exception):
    """A recovery operation declined because doing it would not be safe (it would overwrite or invent student data)."""


# ------------------------------------------------------------------------------------------------ answers
def canonical(answers: dict | None) -> str:
    """Canonical JSON of {question index: option index}; the browser computes the very same string before hashing."""
    return json.dumps({str(k): int(v) for k, v in (answers or {}).items()}, sort_keys=True, separators=(",", ":"))


def answers_hash(answers: dict | None) -> str:
    return hashlib.sha256(canonical(answers).encode()).hexdigest()


def score_answers(code: str, answers: dict | None) -> tuple[int, int]:
    qs = TEST_BY_CODE[code]["questions"]
    a = answers or {}
    return sum(1 for i, q in enumerate(qs) if a.get(str(i)) == q["answer"]), len(qs)


def validate_answers(code: str, raw: object) -> tuple[dict[str, int], list[dict]]:
    """(valid entries, problems). Nothing is silently dropped: every rejected entry is reported and kept in the audit log."""
    qs = TEST_BY_CODE[code]["questions"]
    if not isinstance(raw, dict):
        return {}, [{"key": None, "reason": "answers must be an object of question number to option number"}]
    valid: dict[str, int] = {}
    problems: list[dict] = []
    for k, v in raw.items():
        ks = str(k)
        shown = v if isinstance(v, int) and not isinstance(v, bool) else str(v)[:20]
        if not ks.isdigit() or int(ks) >= len(qs):
            problems.append({"key": ks[:12], "reason": "no such question", "value": shown})
        elif isinstance(v, bool) or not isinstance(v, int) or not 0 <= v < len(qs[int(ks)]["options"]):
            problems.append({"key": ks, "reason": "option out of range", "value": shown})
        else:
            valid[ks] = v
    return valid, problems[:MAX_LIST]


def _kid(key: str | None) -> str | None:
    """We never store the raw idempotency key, only its hash (the client re-derives the same id when it retries)."""
    return hashlib.sha256(key.encode()).hexdigest()[:32] if key else None


def clean_key(key: str | None) -> str | None:
    key = (key or "").strip()
    return key if _KEY_OK.fullmatch(key) else None


# ------------------------------------------------------------------------------------------------ audit log
def _safe(v):
    if isinstance(v, str):
        return v if _HEX64.fullmatch(v) or _UUID.fullmatch(v) else mask(v, 200)
    if v is None or isinstance(v, (bool, int, float)):
        return v
    if isinstance(v, (list, tuple)):
        return [_safe(x) for x in list(v)[: MAX_LIST * 2]]
    if isinstance(v, dict):
        return {str(k)[:40]: _safe(x) for k, x in list(v.items())[:50]}
    return mask(v, 200)


def log_event(db: Session, a: TestAttempt, event: str, actor: str = "server", **detail) -> None:
    """Append one row to the attempt's audit trail. The caller commits (so the row shares the fate of the step it describes)."""
    db.add(QuizSubmissionEvent(attempt_id=a.id, user_id=a.user_id, event=event, actor=actor, detail=_safe(detail)))


def events(db: Session, attempt_id: uuid.UUID, limit: int | None = None) -> list[QuizSubmissionEvent]:
    q = select(QuizSubmissionEvent).where(QuizSubmissionEvent.attempt_id == attempt_id).order_by(QuizSubmissionEvent.seq)
    rows = list(db.scalars(q))
    return rows[-limit:] if limit else rows


def mode_for(email: str | None) -> str:
    return "developer" if (email or "").endswith(DEV_DOMAIN) else "production"


# ------------------------------------------------------------------------------------------------ controlled faults
def armed_fault(db: Session, a: TestAttempt) -> tuple[str | None, bool]:
    """(fault name, persistent). Only ever non-empty for a simulated fixture attempt while Developer Mode is on."""
    if not (a.fault and a.simulated and get_settings().developer_mode):
        return None, False
    u = db.get(User, a.user_id)
    if u is None or not u.email.endswith(DEV_DOMAIN):
        return None, False
    name, _, mode = a.fault.partition(":")
    return (name, mode == "always") if name in FAULTS else (None, False)


def _spend_fault(attempt_id: uuid.UUID, name: str, persistent: bool, point: str) -> None:
    """Record that a simulated fault fired (always in the audit trail, labelled simulated) and disarm it unless it is persistent.
    Own session: the failing transaction may have been rolled back, and this record must survive."""
    with SessionLocal() as db:
        a = db.get(TestAttempt, attempt_id)
        if a is None:
            return
        log_event(db, a, "fault_injected", "server", fault=name, point=point, persistent=persistent, simulated=True)
        if not persistent:
            a.fault = None
        db.commit()


# ------------------------------------------------------------------------------------------------ result integrity + payload
def result_integrity(a: TestAttempt) -> dict:
    """Is the stored result one we can stand behind? Recomputes the score from the frozen answers instead of trusting the column."""
    if a.status != "submitted":
        return {"applicable": False, "ok": None, "problems": []}
    n = len(TEST_BY_CODE[a.test_code]["questions"])
    problems: list[str] = []
    if a.score is None or a.total is None:
        problems.append("score missing")
    else:
        if a.total != n:
            problems.append("total does not match the number of questions")
        if not 0 <= a.score <= a.total:
            problems.append("score outside 0..total")
    src = a.answers_snapshot if a.answers_snapshot is not None else a.answers
    expected = score_answers(a.test_code, src)
    if a.score is not None and a.score != expected[0]:
        problems.append("score differs from a recomputation of the submitted answers")
    return {"applicable": True, "ok": not problems, "problems": problems, "expected": {"score": expected[0], "total": expected[1]}}


def attempt_payload(a: TestAttempt, with_review: bool = False) -> dict:
    """What GET /attempts/{id} returns. A score we cannot stand behind is never shown to the student."""
    t = TEST_BY_CODE[a.test_code]
    out = {"id": str(a.id), "code": a.test_code, "title": t["title"], "minutes": t["minutes"], "status": a.status, "answers": a.answers,
           "score": a.score, "total": a.total, "started_at": a.created_at, "submit_requested_at": a.submit_requested_at,
           "submitted_at": a.submitted_at, "stage": a.stage, "failure_code": a.failure_code,
           "questions": [{"q": q["q"], "options": q["options"]} for q in t["questions"]]}
    if a.status == "submitted":
        integ = result_integrity(a)
        out["result_valid"] = bool(integ["ok"])
        if not integ["ok"]:
            out["score"], out["total"], with_review = None, None, False
    if with_review and a.status == "submitted":
        out["review"] = [{"correct": q["answer"], "yours": a.answers.get(str(i))} for i, q in enumerate(t["questions"])]
    return out


# ------------------------------------------------------------------------------------------------ submit (the durable protocol)
@dataclass
class Submission:
    attempt_id: uuid.UUID
    outcome: str                # accepted | replayed | duplicate
    key_id: str | None
    answers_hash: str | None


def _accept(db: Session, a: TestAttempt, answers: dict, kid: str | None, *, actor: str, via: str) -> None:
    """ONE transaction: freeze the answers, record the idempotency key, move to 'submitting'. Nothing else can fail half-way."""
    snap = {str(k): int(v) for k, v in answers.items()}
    a.answers, a.answers_snapshot, a.answers_hash = dict(snap), dict(snap), answers_hash(snap)
    a.idempotency_key = kid or _kid(f"auto:{a.id}:{a.answers_hash}")
    a.status, a.stage, a.failure_code, a.submit_requested_at = "submitting", "accepted", None, now()
    log_event(db, a, "submit_accepted", actor, key_id=a.idempotency_key, answers=len(snap), answers_hash=a.answers_hash, via=via)


def _lock(db: Session, attempt_id: uuid.UUID) -> TestAttempt | None:
    return db.scalar(select(TestAttempt).where(TestAttempt.id == attempt_id).with_for_update().execution_options(populate_existing=True))


def _reported_key_ids(db: Session, attempt_id: uuid.UUID) -> set[str]:
    return {e.detail.get("key_id") for e in events(db, attempt_id) if e.event in ("submit_received", "client_report") and e.detail.get("key_id")}


def submit(db: Session, attempt_id: uuid.UUID, user: User, key: str | None, answers: object | None, *, trace_id: str | None = None,
           inline: bool = False) -> Submission:
    """Accept a submit request exactly once. Safe to repeat: the same key (or a duplicate click) never grades twice."""
    from app.platform import jobs

    key = clean_key(key)
    kid = _kid(key)
    a = db.get(TestAttempt, attempt_id)
    if a is None or a.user_id != user.id:
        raise SubmitError(404, "NOT_FOUND", "Attempt not found")
    payload = a.answers if answers is None else answers
    valid, problems = validate_answers(a.test_code, payload)

    # (1) the request is stored first, in its own transaction: the student's own words survive whatever fails next
    log_event(db, a, "submit_received", "student", key_id=kid, source="draft" if answers is None else "body", trace_id=trace_id,
              status_at_receipt=a.status, answers=payload if isinstance(payload, dict) else None, answers_hash=answers_hash(valid), problems=problems)
    db.commit()

    fault, persistent = armed_fault(db, a)
    if fault == "api_before_write" and a.status == "in_progress":
        _spend_fault(a.id, fault, persistent, "submit_before_write")          # a 503 after the request was stored, before it was accepted
        raise SubmitError(503, "SUBMIT_UNAVAILABLE", UNAVAILABLE_MSG)

    a = _lock(db, attempt_id)                                                  # serialises concurrent submits of one attempt
    # (2) a submission already exists: never grade twice, never create another
    if a.status != "in_progress":
        replay = kid is not None and kid == a.idempotency_key
        log_event(db, a, "submit_replayed" if replay else "duplicate_submit_ignored", "student", key_id=kid, status=a.status, trace_id=trace_id)
        db.commit()
        return Submission(a.id, "replayed" if replay else "duplicate", kid, a.answers_hash)
    # (3) TEMPORARY hold while ResolveIQ repairs this attempt: only the original request's key may pass; it always expires
    if a.recovery_lock_until and a.recovery_lock_until > now() and (kid is None or kid not in _reported_key_ids(db, a.id)):
        wait = int((a.recovery_lock_until - now()).total_seconds()) + 1
        log_event(db, a, "submit_held", "student", key_id=kid, retry_after_s=wait)
        db.commit()
        raise SubmitError(409, "RECOVERY_IN_PROGRESS", "ResolveIQ is protecting your answers while it finishes your earlier submission. "
                          "Please wait a moment.", retry_after_s=wait)
    # (4) an invalid payload is rejected with the exact reason; the saved answers and the rejected payload are both kept
    if problems:
        log_event(db, a, "submit_rejected", "server", code="INVALID_PAYLOAD", problems=problems, valid_entries=len(valid),
                  draft_entries=len(a.answers or {}), key_id=kid)
        db.commit()
        raise SubmitError(422, "INVALID_PAYLOAD", "Some answers in this submission don't match the test, so it was not submitted. "
                          "Your saved answers are untouched.", problems=problems)
    _accept(db, a, valid, kid, actor="student", via="request")
    db.commit()
    if fault == "api_after_intent":                                           # the request was stored AND accepted, then the response failed
        _spend_fault(a.id, fault, persistent, "submit_after_accept")
        raise SubmitError(503, "SUBMIT_UNAVAILABLE", UNAVAILABLE_MSG)
    jobs.start_grading(a.id, inline=inline)
    return Submission(a.id, "accepted", kid, a.answers_hash)


# ------------------------------------------------------------------------------------------------ grading
def grade_attempt(attempt_id: uuid.UUID, delay: float = GRADING_SECONDS, *, actor: str = "grader", report: bool = True) -> dict:
    """Grade the frozen submission. Idempotent: only a 'submitting' attempt is graded, once, under a row lock. Never raises.
    `report=False` is used by recovery tools that are already inside an incident."""
    try:
        with SessionLocal() as db:
            a = db.get(TestAttempt, attempt_id)
            if a is None or a.status != "submitting":
                return {"ok": True, "outcome": "skipped", "status": a.status if a else None}
            a.stage, a.failure_code = "grading", None
            log_event(db, a, "grading_started", actor, recovery=a.recovery_count)
            db.commit()
        if delay:
            time.sleep(delay)
        with SessionLocal() as db:
            a = _lock(db, attempt_id)
            if a is None or a.status != "submitting":
                return {"ok": True, "outcome": "skipped", "status": a.status if a else None}
            snap = a.answers_snapshot if a.answers_snapshot is not None else dict(a.answers or {})
            if a.answers_snapshot is None:                      # attempt from before durable submissions: freeze what we have now
                a.answers_snapshot, a.answers_hash = dict(snap), answers_hash(snap)
            fault, persistent = armed_fault(db, a)
            if fault == "partial_write":
                a.answers = {}                                   # step 1 of a two-step write is committed ...
                db.commit()
                raise QuizFault(fault, persistent, "the process stopped between the two writes of the grading step")
            score, total = score_answers(a.test_code, snap)
            if fault == "score_error":
                score = total + 2                                # an impossible score is written
            if fault == "score_null":
                score = None
            a.score, a.total = score, total
            a.status, a.submitted_at, a.stage, a.failure_code = "submitted", now(), "graded", None
            if fault == "db_commit":
                db.flush()                                       # the writes really happened inside the transaction ...
                raise QuizFault(fault, persistent, "database connection lost during COMMIT; the transaction was rolled back")
            log_event(db, a, "grading_completed", actor, score=score, total=total, answers_hash=a.answers_hash)
            db.commit()
    except QuizFault as f:
        return _grading_failed(attempt_id, f, f.name, f.persistent, report)
    except Exception as e:  # noqa: BLE001 - recorded, reported and recoverable; a grading thread must never die silently
        return _grading_failed(attempt_id, e, None, False, report)
    return _after_grading(attempt_id, report)


def _grading_failed(attempt_id: uuid.UUID, exc: Exception, fault: str | None, persistent: bool, report: bool) -> dict:
    if fault:
        _spend_fault(attempt_id, fault, persistent, "grading")
    with SessionLocal() as db:
        a = db.get(TestAttempt, attempt_id)
        if a is None:                                           # the student's account was deleted while grading ran
            return {"ok": False, "outcome": "gone"}
        db_error = fault in ("db_commit", "partial_write") or isinstance(exc, DBAPIError)
        a.stage, a.failure_code = "grading_failed", "DB_TRANSACTION" if db_error else "GRADING_ERROR"
        log_event(db, a, "grading_failed", "grader", error=type(exc).__name__, message=str(exc)[:160], failure_code=a.failure_code,
                  live_answers=len(a.answers or {}), snapshot_answers=len(a.answers_snapshot or {}), answers_hash=a.answers_hash)
        db.commit()
    out = {"ok": False, "outcome": "failed", "error": type(exc).__name__}
    if report:
        out["incident"] = report_failure(attempt_id, "grading_failed", "Grading the submission failed and was rolled back")
    return out


def _after_grading(attempt_id: uuid.UUID, report: bool) -> dict:
    """Independent check of what the grader just wrote (the writer's own success is never trusted)."""
    with SessionLocal() as db:
        a = db.get(TestAttempt, attempt_id)
        if a is None:
            return {"ok": False, "outcome": "gone"}
        integ = result_integrity(a)
        if integ["ok"]:
            return {"ok": True, "outcome": "graded", "score": a.score, "total": a.total}
        a.failure_code = "SCORE_INVALID"
        log_event(db, a, "result_invalid", "grader", problems=integ["problems"], score=a.score, total=a.total, expected=integ.get("expected"))
        db.commit()
    out = {"ok": False, "outcome": "result_invalid", "problems": integ["problems"]}
    if report:
        out["incident"] = report_failure(attempt_id, "result_invalid", "The stored score failed the integrity check: " + "; ".join(integ["problems"]))
    return out


# ------------------------------------------------------------------------------------------------ detection -> incident -> investigation
def protect(db: Session, a: TestAttempt, seconds: int | None = None) -> None:
    """Start (or extend) the TEMPORARY hold on a second submit. It always expires on its own; it is never a lock-out."""
    until = now() + timedelta(seconds=seconds or get_settings().quiz_protect_s)
    if not (a.recovery_lock_until and a.recovery_lock_until > now()):
        log_event(db, a, "protection_started", "resolveiq", until=until.isoformat())
    a.recovery_lock_until = until


def release(db: Session, a: TestAttempt, reason: str) -> None:
    if a.recovery_lock_until:
        a.recovery_lock_until = None
        log_event(db, a, "protection_released", "resolveiq", reason=reason)


def report_failure(attempt_id: uuid.UUID, code: str, summary: str, *, source: str = "server") -> str | None:
    """Open (or join) the incident for this attempt and start the automatic investigation. Never raises: reporting a failure
    must not be able to make the failure worse."""
    try:
        from app.monitoring import detector

        fresh = False
        with SessionLocal() as db:
            a = db.get(TestAttempt, attempt_id)
            if a is None:
                return None
            inc, how = detector.quiz_failure(db, a, code, summary, source=source)
            protect(db, a)
            log_event(db, a, "incident_opened" if how in ("created", "reopened") else "incident_updated", "resolveiq",
                      incident=str(inc.id), how=how, code=code)
            fresh = how in ("created", "reopened")
            if fresh:                                            # the student's own submission: ResolveIQ takes responsibility at once
                inc.student_response, inc.status = "auto_protect", "investigating"
            db.commit()
            inc_id = inc.id
        if fresh:
            launch_investigation(inc_id)
        return str(inc_id)
    except Exception:  # noqa: BLE001
        log.exception("could not report quiz failure %s for %s", code, attempt_id)
        return None


def launch_investigation(incident_id: uuid.UUID, *, inline: bool | None = None) -> None:
    """Run the supervisor (context -> diagnose -> plan -> act -> verify | escalate) for this incident on its own session."""
    def work() -> None:
        from app.agents.supervisor import Supervisor
        with SessionLocal() as db:
            try:
                Supervisor(db).investigate(db.get(Incident, incident_id))
                db.commit()
            except Exception:  # noqa: BLE001
                log.exception("quiz investigation crashed for incident %s", incident_id)
                db.rollback()
                try:                                             # the answers are preserved either way: hand over to a person
                    inc = db.get(Incident, incident_id)
                    Supervisor(db).escalate(inc, "The automatic investigation stopped unexpectedly.")
                    db.commit()
                except Exception:  # noqa: BLE001
                    log.exception("could not escalate incident %s", incident_id)
                    db.rollback()
                    inc = db.get(Incident, incident_id)
                    inc.status = "unresolved"
                    db.commit()

    if RUN_INLINE if inline is None else inline:
        work()
    else:
        threading.Thread(target=work, daemon=True, name=f"quiz-recover-{incident_id}").start()


def attempt_of(db: Session, inc: Incident) -> TestAttempt | None:
    if inc.kind != "submission_stuck" or ":" not in (inc.fingerprint or ""):
        return None
    try:
        return db.get(TestAttempt, uuid.UUID(inc.fingerprint.split(":", 1)[1]))
    except ValueError:
        return None


def on_incident_closed(db: Session, inc: Incident, outcome: str, detail: str = "") -> None:
    """Supervisor hook: the student is never left locked out, and the outcome is written to the attempt's own audit trail."""
    a = attempt_of(db, inc)
    if a is None:
        return
    release(db, a, outcome)
    log_event(db, a, "recovery_verified" if outcome == "verified_resolved" else "escalated_to_human", "resolveiq", incident=str(inc.id),
              outcome=outcome, detail=detail[:200], ticket=str(inc.ticket_id) if inc.ticket_id else None, answers_hash=a.answers_hash)
    log_event(db, a, "student_notified", "resolveiq", outcome=outcome)


# ------------------------------------------------------------------------------------------------ inspection (read only)
def _summary(e: QuizSubmissionEvent) -> str:
    d = e.detail or {}
    bits = [f"{k}={d[k]}" for k in ("code", "fault", "point", "failure_code", "error", "status", "via", "op", "outcome", "score", "total", "how", "reason") if k in d]
    return " ".join(str(b) for b in bits)[:110]


def inspect(db: Session, a: TestAttempt) -> dict:
    """Everything the investigation can verify about one submission: request, response, backend log, database state and what the
    browser reported. Read-only."""
    evs = events(db, a.id)
    by: dict[str, list[QuizSubmissionEvent]] = {}
    for e in evs:
        by.setdefault(e.event, []).append(e)
    snap = a.answers_snapshot
    live_hash = answers_hash(a.answers)
    snap_hash = answers_hash(snap) if snap is not None else None
    integ = result_integrity(a)
    age = int((now() - a.submit_requested_at).total_seconds()) if a.submit_requested_at else None
    rejected = by.get("submit_rejected", [])
    received = by.get("submit_received", [])
    failed = by.get("grading_failed", [])
    reports = [{"state": e.detail.get("state"), "http_status": e.detail.get("http_status"), "code": e.detail.get("code")} for e in by.get("client_report", [])][-6:]
    since = now() - timedelta(minutes=10)
    backend_5xx = [t for t in db.scalars(select(TelemetryEvent).where(TelemetryEvent.user_id == a.user_id, TelemetryEvent.source == "backend",
                                                                      TelemetryEvent.occurred_at >= since))
                   if "/attempts/" in str((t.payload or {}).get("path", "")) and int((t.payload or {}).get("status", 0) or 0) >= 500]
    newer = db.scalar(select(func.count()).select_from(TestAttempt).where(TestAttempt.user_id == a.user_id, TestAttempt.test_code == a.test_code,
                                                                          TestAttempt.id != a.id, TestAttempt.created_at >= a.created_at)) or 0
    return {
        "attempt": {"id": str(a.id), "test": a.test_code, "status": a.status, "stage": a.stage, "failure_code": a.failure_code, "pending_seconds": age,
                    "recovery_count": a.recovery_count, "simulated": a.simulated},
        "answers": {"saved": len(a.answers or {}), "snapshot": len(snap) if snap is not None else None, "recorded_hash": a.answers_hash,
                    "live_hash": live_hash, "snapshot_hash": snap_hash,
                    "snapshot_intact": (snap_hash == a.answers_hash) if snap is not None and a.answers_hash else None,
                    "live_matches_snapshot": (live_hash == snap_hash) if snap is not None else None,
                    "lost": bool(snap) and not a.answers},
        "result": {"score": a.score, "total": a.total, "integrity_ok": integ["ok"], "problems": integ["problems"], "expected": integ.get("expected")},
        "request": {"received": len(received), "accepted": bool(by.get("submit_accepted")), "rejected": ({"problems": rejected[-1].detail.get("problems")} if rejected else None),
                    "replays": len(by.get("submit_replayed", [])), "duplicates": len(by.get("duplicate_submit_ignored", [])),
                    "held": len(by.get("submit_held", [])), "key_id": a.idempotency_key,
                    "last_received_hash": received[-1].detail.get("answers_hash") if received else None},
        "grading": {"started": len(by.get("grading_started", [])), "completed": bool(by.get("grading_completed")),
                    "failed": ({"error": failed[-1].detail.get("error"), "failure_code": failed[-1].detail.get("failure_code")} if failed else None)},
        "client": {"reports": reports, "render_failed": any(r["state"] == "render_failed" for r in reports),
                   "session_expired": any(r["state"] == "session_expired" or r["code"] == "SESSION_EXPIRED" for r in reports),
                   "submit_failed": any(r["state"] == "failed" for r in reports), "stalled": any(r["state"] == "stalled" for r in reports)},
        "backend": {"submit_5xx": len(backend_5xx), "recorded_5xx_statuses": sorted({int((t.payload or {}).get("status", 0)) for t in backend_5xx})},
        "simulated_faults": [{"fault": e.detail.get("fault"), "point": e.detail.get("point"), "persistent": e.detail.get("persistent")} for e in by.get("fault_injected", [])],
        "other_attempts_since": int(newer),
        "lock": {"active": bool(a.recovery_lock_until and a.recovery_lock_until > now()), "until": a.recovery_lock_until.isoformat() if a.recovery_lock_until else None},
        "log": [{"seq": e.seq, "event": e.event, "actor": e.actor, "at": e.created_at.isoformat(), "summary": _summary(e)} for e in evs[-14:]],
        "events_total": len(evs),
    }


# ------------------------------------------------------------------------------------------------ recovery operations (called by tools)
def _owned_locked(db: Session, user_id: uuid.UUID, attempt_id: uuid.UUID) -> TestAttempt:
    a = _lock(db, attempt_id)
    if a is None or a.user_id != user_id:
        raise RecoveryRefused("Attempt not found for this student")
    return a


def _intent(db: Session, a: TestAttempt) -> dict | None:
    """The student's recorded request to submit: the server's own request log (preferred), or a browser report whose answers hash
    matches the saved draft. ResolveIQ only ever completes a submission the student asked for; with no recorded request it refuses."""
    for e in reversed(events(db, a.id)):
        if e.event == "submit_received" and not (e.detail.get("problems")) and isinstance(e.detail.get("answers"), dict):
            valid, problems = validate_answers(a.test_code, e.detail["answers"])
            if valid and not problems:
                return {"source": "request_log", "key_id": e.detail.get("key_id"), "answers": valid}
        if e.event == "client_report" and e.detail.get("state") in ("failed", "session_expired") and e.detail.get("answers_hash"):
            draft, problems = validate_answers(a.test_code, a.answers)
            if draft and not problems and answers_hash(draft) == e.detail["answers_hash"]:
                return {"source": "client_report", "key_id": e.detail.get("key_id"), "answers": draft}
    return None


def _finish(op: str, attempt_id: uuid.UUID, db: Session, a: TestAttempt, **detail) -> dict:
    a.recovery_count = (a.recovery_count or 0) + 1
    log_event(db, a, "recovery_action", "resolveiq", op=op, **detail)
    db.commit()
    res = grade_attempt(attempt_id, 0, actor="resolveiq", report=False)
    if not res.get("ok"):
        raise RuntimeError(f"grading failed again ({res.get('error')}); the preserved answers were not changed")
    return {"op": op, "grading": res.get("outcome"), "score": res.get("score"), "total": res.get("total"), **detail}


def recover_retry(user_id: uuid.UUID, attempt_id: uuid.UUID) -> dict:
    """Complete the student's recorded submission with the same idempotency key. Idempotent: an already-submitted attempt is a no-op."""
    with SessionLocal() as db:
        a = _owned_locked(db, user_id, attempt_id)
        if a.status == "submitted":
            return {"op": "retry", "outcome": "already_submitted"}
        if a.status == "submitting":
            return _finish("retry", attempt_id, db, a, outcome="grading_restarted", answers_hash=a.answers_hash)
        if a.status != "in_progress":
            raise RecoveryRefused(f"Attempt is '{a.status}'; nothing to retry")
        intent = _intent(db, a)
        if intent is None:
            raise RecoveryRefused("There is no recorded request from the student to submit; ResolveIQ never submits on its own.")
        _accept(db, a, intent["answers"], intent["key_id"], actor="resolveiq", via=intent["source"])
        return _finish("retry", attempt_id, db, a, outcome="submission_completed", intent=intent["source"], answers_hash=a.answers_hash)


def recover_restore(user_id: uuid.UUID, attempt_id: uuid.UUID) -> dict:
    """Restore the submission's state after a failed transaction, from the preserved snapshot: live answers that were lost are
    refilled from it, the status goes back to 'submitting', grading runs again. Live answers are never overwritten if they differ."""
    with SessionLocal() as db:
        a = _owned_locked(db, user_id, attempt_id)
        if a.status == "submitted":
            return {"op": "restore", "outcome": "already_submitted"}
        snap = a.answers_snapshot
        if snap is None or not a.answers_hash or answers_hash(snap) != a.answers_hash:
            raise RecoveryRefused("The preserved snapshot is missing or does not match its recorded hash; nothing is restored.")
        if a.status not in ("submitting", "failed") and a.stage != "grading_failed":
            raise RecoveryRefused(f"Attempt is '{a.status}'; there is no failed submission to restore")
        live = a.answers or {}
        restored = 0
        if live != snap:
            if any(snap.get(k) != v for k, v in live.items()):
                raise RecoveryRefused("The live answers conflict with the preserved snapshot; they are not overwritten without a person's review.")
            restored = len(snap) - len(live)
            a.answers = dict(snap)
        a.status, a.stage, a.failure_code = "submitting", "accepted", None
        return _finish("restore", attempt_id, db, a, outcome="state_restored", answers_restored=restored, answers_hash=a.answers_hash)


def recover_compute_score(user_id: uuid.UUID, attempt_id: uuid.UUID) -> dict:
    """The attempt is submitted but has no score: compute it for the first time from the preserved answers. Never overwrites a score."""
    with SessionLocal() as db:
        a = _owned_locked(db, user_id, attempt_id)
        if a.status != "submitted" or a.score is not None:
            raise RecoveryRefused("Only a submitted attempt with no score can be computed; an existing score is never overwritten here.")
        src = a.answers_snapshot if a.answers_snapshot is not None else a.answers
        a.score, a.total = score_answers(a.test_code, src)
        a.failure_code = None
        log_event(db, a, "score_computed", "resolveiq", score=a.score, total=a.total, answers_hash=a.answers_hash)
        a.recovery_count = (a.recovery_count or 0) + 1
        db.commit()
        return {"op": "compute_score", "score": a.score, "total": a.total}


def recover_recalculate_score(user_id: uuid.UUID, attempt_id: uuid.UUID) -> dict:
    """Replace a stored score that does not match the submitted answers. Approval-gated by the registry; the previous value is kept
    in the audit trail so nothing is lost."""
    with SessionLocal() as db:
        a = _owned_locked(db, user_id, attempt_id)
        if a.status != "submitted" or a.score is None:
            raise RecoveryRefused("Only a submitted attempt with an existing score can be recalculated")
        src = a.answers_snapshot if a.answers_snapshot is not None else a.answers
        score, total = score_answers(a.test_code, src)
        if (a.score, a.total) == (score, total):
            return {"op": "recalculate_score", "outcome": "already_correct", "score": score, "total": total}
        before = {"score": a.score, "total": a.total}
        a.score, a.total, a.failure_code = score, total, None
        a.recovery_count = (a.recovery_count or 0) + 1
        log_event(db, a, "score_recalculated", "resolveiq", previous=before, new={"score": score, "total": total}, answers_hash=a.answers_hash)
        db.commit()
        return {"op": "recalculate_score", "previous": before, "score": score, "total": total}


def recover_submit_saved(user_id: uuid.UUID, attempt_id: uuid.UUID) -> dict:
    """The student's submission was rejected for an invalid payload: submit the VALID saved answers. The rejected entries stay in the
    audit trail (`submit_received` / `submit_rejected`); nothing is deleted. Approval-gated by the registry."""
    with SessionLocal() as db:
        a = _owned_locked(db, user_id, attempt_id)
        if a.status != "in_progress":
            raise RecoveryRefused(f"Attempt is '{a.status}'; there is no rejected submission to complete")
        rejected = next((e for e in reversed(events(db, a.id)) if e.event == "submit_rejected"), None)
        received = next((e for e in reversed(events(db, a.id)) if e.event == "submit_received"), None)
        if rejected is None or received is None:
            raise RecoveryRefused("There is no rejected submission from the student to complete")
        draft, problems = validate_answers(a.test_code, a.answers)
        payload_valid, _ = validate_answers(a.test_code, received.detail.get("answers") if isinstance(received.detail.get("answers"), dict) else {})
        answers = draft or payload_valid
        if problems or not answers:
            raise RecoveryRefused("There are no valid saved answers to submit")
        _accept(db, a, answers, received.detail.get("key_id"), actor="resolveiq", via="valid_saved_answers")
        return _finish("submit_saved", attempt_id, db, a, outcome="submitted_valid_answers", set_aside=len(rejected.detail.get("problems") or []),
                       answers_hash=a.answers_hash)
