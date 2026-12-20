"""Deterministic diagnostic checks. Facts come from code and data, never from an LLM."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.agents.schemas import CheckResult
from app.config import get_settings
from app.db.models import ResumeJob, TelemetryEvent, TestAttempt, User
from app.llm import router as llm
from app.monitoring import otel
from app.platform import jobs, media
from app.platform.access import course_access
from app.platform.catalog import LESSON_INDEX


def access(db: Session, user: User, course_code: str | None) -> CheckResult:
    if not course_code:
        return CheckResult(name="course_access", status="unknown", facts={"reason": "no course identified"})
    a = course_access(db, user, course_code)
    return CheckResult(name="course_access", status="pass" if a.allowed else "fail", simulated=True,
                       facts={"code": a.code, "payment_status": a.payment_status, "access_status": a.access_status, "course": course_code})


def playback(db: Session, user: User, lesson_id: str | None) -> CheckResult:
    """Same decision the real /playback endpoint makes, evaluated server-side without HTTP."""
    hit = LESSON_INDEX.get(lesson_id or "")
    if not hit:
        return CheckResult(name="playback_authorisation", status="unknown", facts={"reason": "lesson unknown"})
    code, lesson = hit
    if lesson.get("preview"):
        return CheckResult(name="playback_authorisation", status="pass", facts={"code": "PREVIEW"}, simulated=True)
    a = course_access(db, user, code)
    return CheckResult(name="playback_authorisation", status="pass" if a.allowed else "fail", facts={"code": a.code}, simulated=True)


def media_file() -> CheckResult:
    ok = media.ASSET.exists() and media.ASSET.stat().st_size > 0
    return CheckResult(name="media_file", status="pass" if ok else "fail", facts={"exists": ok})


def database(db: Session) -> CheckResult:
    t0 = time.perf_counter()
    try:
        db.execute(text("select 1"))
        return CheckResult(name="database", status="pass", facts={"ms": int((time.perf_counter() - t0) * 1000)})
    except Exception as e:  # noqa: BLE001
        return CheckResult(name="database", status="fail", facts={"error": type(e).__name__})


def backend_errors(db: Session, path: str | None, trace_ids: list[str], window_s: int = 300) -> CheckResult:
    """Did the SERVER see/cause the failure? Uses backend 5xx events and OpenTelemetry spans for the client's trace ids."""
    since = datetime.now(timezone.utc) - timedelta(seconds=window_s)
    q = select(TelemetryEvent).where(TelemetryEvent.kind == "backend_request", TelemetryEvent.occurred_at >= since)
    evs = [e for e in db.scalars(q) if (e.payload or {}).get("status", 0) >= 500 and (not path or (e.payload or {}).get("path") == path)]
    spans = [s for tid in trace_ids for s in otel.spans_for(tid)]
    server_5xx = [s for s in spans if (s.get("http_status") or 0) >= 500 or s.get("status") == "ERROR"]
    reached = bool(spans)
    return CheckResult(name="backend_errors", status="fail" if (evs or server_5xx) else "pass",
                       facts={"backend_5xx_events": len(evs), "distinct_users": len({e.user_id for e in evs}), "traces_checked": len(trace_ids),
                              "server_saw_request": reached, "server_error_spans": len(server_5xx)})


def attempt(db: Session, attempt_id: str | None) -> CheckResult:
    a = db.get(TestAttempt, attempt_id) if attempt_id else None
    if not a:
        return CheckResult(name="attempt_state", status="unknown", facts={"reason": "attempt not found"})
    age = int((datetime.now(timezone.utc) - a.submit_requested_at).total_seconds()) if a.submit_requested_at else None
    return CheckResult(name="attempt_state", status="pass" if a.status == "submitted" else "fail",
                       facts={"status": a.status, "answers_saved": len(a.answers or {}), "pending_seconds": age, "score": a.score})


def resume_job(db: Session, job_id: str | None) -> CheckResult:
    j = db.get(ResumeJob, job_id) if job_id else None
    if not j:
        return CheckResult(name="resume_job", status="unknown", facts={"reason": "job not found"})
    ref = j.started_at or j.created_at
    return CheckResult(name="resume_job", status="pass" if j.status == "done" else "fail",
                       facts={"status": j.status, "age_seconds": int((datetime.now(timezone.utc) - ref).total_seconds()), "attempts": j.attempts,
                              "error": j.error, "payload_has_name": bool((j.payload or {}).get("name"))})


def model_health(provider_id: str | None) -> CheckResult:
    pid = provider_id or llm.default_id("main")
    h = llm.health(pid, force=True)
    return CheckResult(name="model_health", status="pass" if h.status == "available" else "fail",
                       facts={"provider": pid, "status": h.status, "latency_ms": h.latency_ms, "detail": h.detail})


def healthy_alternative(exclude: str) -> str | None:
    for p in llm.registry().values():
        if p.id != exclude and p.configured and llm.health(p.id, force=True).status == "available":
            return p.id
    return None
