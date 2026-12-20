"""Passive problem detection.

Two inputs, one rule set:
  * event rules  - run when the browser (or backend middleware) reports something
  * state sweeps - run on a timer against server state, so problems with NO exception and NO error response
                   (a submission that never completes, a resume job that never finishes, payment/access mismatch)
                   are still found.

Thresholds come from Settings (env-configurable). Single failures and short delays are deliberately ignored:
an incident needs repeated failures, a long wait, or a deterministic denial. Same code serves Production and
Developer Mode; only `mode` (and which rows the sweep may touch) differs."""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Incident, ResumeJob, SimEnrollment, SimPayment, TelemetryEvent, TestAttempt, User
from app.monitoring import incidents as inc_svc

PLAYBACK_PATH = "/platform/lessons/:id/playback"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _failed(p: dict) -> bool:
    return bool(p.get("network_error") or p.get("timeout") or int(p.get("status", 0) or 0) >= 500)


def _entry(ev: TelemetryEvent, summary: str) -> dict:
    return {"event_id": str(ev.id), "kind": ev.kind, "at": (ev.occurred_at or _now()).isoformat(), "summary": summary[:200],
            "trace_id": ev.trace_id, "source": ev.source}


def _recent(db: Session, ev: TelemetryEvent, kind: str, window_s: int) -> list[TelemetryEvent]:
    since = (ev.occurred_at or _now()) - timedelta(seconds=window_s)
    return list(db.scalars(select(TelemetryEvent).where(
        TelemetryEvent.user_id == ev.user_id, TelemetryEvent.mode == ev.mode, TelemetryEvent.kind == kind,
        TelemetryEvent.occurred_at >= since).order_by(TelemetryEvent.occurred_at)))


def _open(db: Session, ev: TelemetryEvent, kind: str, target: str, severity: str, summary: str, **kw):
    inc, how = inc_svc.upsert(db, user_id=ev.user_id, session_id=ev.session_id, kind=kind, target=target, mode=ev.mode, page=ev.page,
                              activity=ev.activity, severity=severity, evidence=_entry(ev, summary), scenario=kw.get("scenario"))
    ev.incident_id = inc.id
    return inc


def on_event(db: Session, ev: TelemetryEvent) -> Incident | None:
    s = get_settings()
    k, p = ev.kind, ev.payload or {}
    if ev.user_id is None:
        return None

    if k == "api_request":
        path, status = p.get("path", ""), int(p.get("status", 0) or 0)
        if path == PLAYBACK_PATH and status == 403:   # deterministic denial: meaningful on the first occurrence
            return _open(db, ev, "playback_failure", f"lesson:{p.get('code') or 'denied'}", "warning", f"Playback request denied ({p.get('code') or 403})")
        if path == "/auth/refresh" and status == 401:
            rejected = [e for e in _recent(db, ev, "api_request", s.det_api_window_s)
                        if (e.payload or {}).get("path") == "/auth/refresh" and (e.payload or {}).get("status") == 401]
            if len(rejected) >= 2:
                return _open(db, ev, "auth_session", "refresh", "warning", "Session refresh rejected repeatedly")
            return None
        if _failed(p):
            same = [e for e in _recent(db, ev, "api_request", s.det_api_window_s) if (e.payload or {}).get("path") == path]
            last_ok = max((e.occurred_at for e in same if not _failed(e.payload or {}) and int((e.payload or {}).get("status", 0) or 0) < 400), default=None)
            fails = [e for e in same if _failed(e.payload or {}) and (last_ok is None or e.occurred_at > last_ok)]
            if len(fails) >= s.det_api_failures:
                return _open(db, ev, "api_unreliable", path, "error", f"{len(fails)} failures of {path} in {s.det_api_window_s}s")
        return None

    if k == "video_state":
        st = p.get("state")
        if st == "playing":
            _close_transient(db, ev, "playback_failure")
            return None
        if st == "error":
            return _open(db, ev, "playback_failure", f"lesson:error:{p.get('lesson', '')}", "error", f"Video element error (code {p.get('error_code')})")
        if st in ("loading", "buffering", "stalled") and int(p.get("wait_ms", 0) or 0) >= s.det_video_wait_s * 1000:
            return _open(db, ev, "playback_failure", f"lesson:stall:{p.get('lesson', '')}", "warning", f"Video stuck {st} for {int(p.get('wait_ms', 0)) // 1000}s")
        return None

    if k == "mic_error":
        return _open(db, ev, "mic_permission", "mic", "warning", f"Microphone unavailable ({p.get('name')})")

    if k == "ai_feature":
        st, wait = p.get("state"), int(p.get("wait_ms", 0) or 0)
        if st in ("timeout", "error") or (st != "ok" and wait >= s.det_ai_unresponsive_s * 1000):
            n = sum(1 for e in _recent(db, ev, "ai_feature", s.det_api_window_s * 3) if (e.payload or {}).get("state") in ("timeout", "error")
                    and (e.payload or {}).get("feature") == p.get("feature"))
            if st == "timeout" or wait >= s.det_ai_unresponsive_s * 1000 or n >= 2:
                return _open(db, ev, "ai_unresponsive", str(p.get("feature") or "ai"), "warning", f"{p.get('feature')} {st} after {wait // 1000}s")
        return None

    if k in ("js_error", "unhandled_rejection"):
        msg = str(p.get("message", ""))[:120]
        same = [e for e in _recent(db, ev, k, s.det_api_window_s * 2) if str((e.payload or {}).get("message", ""))[:120] == msg]
        if len(same) >= 3:
            return _open(db, ev, "js_exceptions", hashlib.sha1(msg.encode()).hexdigest()[:10], "error", f"Same error {len(same)}x: {msg[:80]}")
        return None

    if k == "submission_state":
        st, wait = p.get("state"), int(p.get("wait_ms", 0) or 0)
        if st == "failed" or (st == "requested" and wait >= s.det_submission_pending_s * 1000):
            return _open(db, ev, "submission_stuck", str(p.get("attempt") or "attempt"), "error", f"Submission {st} (waited {wait // 1000}s)")
        return None

    if k == "job_state":
        st, wait = p.get("state"), int(p.get("wait_ms", 0) or 0)
        if st == "failed" or (st in ("queued", "processing") and wait >= s.det_job_stuck_s * 1000):
            return _open(db, ev, "job_stuck", str(p.get("id") or p.get("job") or "job"), "error", f"{p.get('job')} job {st} ({wait // 1000}s)")
        return None

    if k == "page_view" and p.get("feature") in ("course", "lesson"):
        return check_access_mismatch(db, ev)
    return None


def _close_transient(db: Session, ev: TelemetryEvent, kind: str) -> None:
    """A later success means the earlier stall was transient: dismiss it quietly (no student notification)."""
    for inc in db.scalars(select(Incident).where(Incident.user_id == ev.user_id, Incident.kind == kind, Incident.mode == ev.mode,
                                                  Incident.status == "detected")):
        if any("403" in (e.get("summary", "")) or "denied" in e.get("summary", "") for e in inc.evidence or []):
            continue  # a denial is not transient
        inc.status, inc.notify_student = "dismissed", False
        inc.resolution = {"auto": "transient", "note": "Playback recovered by itself before any intervention."}


def check_access_mismatch(db: Session, ev: TelemetryEvent) -> Incident | None:
    """State-based: payment says success but course access was never granted."""
    user = db.get(User, ev.user_id)
    if not user or not user.techsnap_student_ref:
        return None
    ref = user.techsnap_student_ref
    pay = db.scalar(select(SimPayment).where(SimPayment.student_ref == ref).order_by(SimPayment.paid_at.desc()))
    enr = db.scalar(select(SimEnrollment).where(SimEnrollment.student_ref == ref))
    if pay and pay.status == "success" and enr and enr.access_status != "active":
        return _open(db, ev, "access_mismatch", f"{pay.course_code}", "warning", f"Payment success but access is '{enr.access_status}' for {pay.course_code}")
    return None


def sweep(db: Session, mode: str = "production") -> list[Incident]:
    """Timer-driven checks against server state. Production touches only real rows; Developer Mode only simulated fixtures."""
    s = get_settings()
    dev = mode == "developer"
    t, found = _now(), []

    def synth(user_id, kind, target, severity, summary, check, detail):
        ev = TelemetryEvent(user_id=user_id, session_id="sweeper", mode=mode, source="developer" if dev else "sweeper", kind="state_check",
                            severity=severity, payload={"check": check, "target": target[:60], "state": "stuck", "detail": detail[:200]}, occurred_at=t)
        db.add(ev)
        db.flush()
        found.append(_open(db, ev, kind, target, severity, summary))

    for a in db.scalars(select(TestAttempt).where(TestAttempt.status == "submitting", TestAttempt.simulated == dev)):
        if a.submit_requested_at and (t - a.submit_requested_at).total_seconds() >= s.det_submission_pending_s:
            synth(a.user_id, "submission_stuck", str(a.id), "error", f"Submission pending {(t - a.submit_requested_at).seconds}s",
                  "attempt_status", f"attempt {a.test_code} status=submitting")
    for j in db.scalars(select(ResumeJob).where(ResumeJob.status.in_(("queued", "processing")), ResumeJob.simulated == dev)):
        ref_t = j.started_at or j.created_at
        if (t - ref_t).total_seconds() >= s.det_job_stuck_s:
            synth(j.user_id, "job_stuck", str(j.id), "error", f"Resume job {j.status} for {(t - ref_t).seconds}s", "resume_job_status", f"job status={j.status}")
    return [i for i in found if i is not None]
