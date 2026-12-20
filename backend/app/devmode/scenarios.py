"""DEVELOPER MODE - controlled, clearly labelled SIMULATED scenarios used ONLY to validate the pipeline.

 * Everything created here carries mode='developer' (events, incidents, tool audit) and lives on throw-away
   fixture users (@dev-fixture.example.com / refs DEV-*). Production views never include it, and real student
   data is never touched (the tool registry refuses a developer incident on a real user and vice-versa).
 * The detector, diagnostic, resolution and verification code is EXACTLY the production code; only the event
   source differs. Outcomes are not hard-coded: each scenario states what *should* happen, and the runner
   compares that with what the pipeline actually did, using a ground-truth check that does not rely on the
   Verification agent."""
from __future__ import annotations

import secrets
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.agents.supervisor import Supervisor
from app.core.security import hash_password
from app.db.models import (Incident, ResumeJob, SimEnrollment, SimPayment, SimStudent, SupportTicket, TelemetryEvent, TestAttempt, User)
from app.monitoring import detector
from app.monitoring.ingest import ingest
from app.platform.access import course_access
from app.agents.tools import DEV_DOMAIN
from app.platform import jobs

LESSON = "/learn/FULLSTACK-101/FULLSTACK-101-L2"
_HASH: str | None = None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _dev_hash() -> str:
    global _HASH
    if _HASH is None:
        _HASH = hash_password(secrets.token_hex(16))
    return _HASH


def make_user(db: Session, tag: str, *, payment: str | None = None, access: str | None = None) -> User:
    ref = f"DEV-{secrets.token_hex(4).upper()}"
    u = User(email=f"dev-{tag}-{secrets.token_hex(3)}{DEV_DOMAIN}", name=f"Dev Fixture ({tag})", password_hash=_dev_hash(), role="student",
             techsnap_student_ref=ref, diagnostics_consent=True)
    db.add(u)
    db.add(SimStudent(ref=ref, email=u.email, name=u.name))
    db.flush()
    if payment:
        db.add(SimPayment(student_ref=ref, course_code="FULLSTACK-101", amount_inr=4999, status=payment, paid_at=_now()))
    if access:
        db.add(SimEnrollment(student_ref=ref, course_code="FULLSTACK-101", access_status=access))
    db.flush()
    return u


def ev(kind: str, payload: dict | None = None, page: str | None = LESSON, severity: str = "info") -> dict:
    return {"kind": kind, "payload": payload or {}, "page": page, "severity": severity, "activity": "developer-scenario"}


def api(path: str, status: int, **kw) -> dict:
    return ev("api_request", {"method": "GET", "path": path, "status": status, "duration_ms": kw.pop("duration_ms", 120), **kw}, severity="error" if status >= 500 else "info")


@dataclass
class Scenario:
    id: str
    title: str
    description: str
    expect_kind: str | None                       # None = negative control: NO incident may be raised
    expect_root: str | None = None
    expect_outcome: str | None = None             # verified_resolved | escalated | awaiting_verification
    setup: Callable[[Session], User] = None       # type: ignore[assignment]
    events: Callable[[Session, User], list[dict]] = lambda db, u: []
    sweep: bool = False                           # detection by state sweep rather than browser events
    approve: bool = False
    followup: Callable[[Session, User], list[dict]] | None = None     # client signal after the student acts
    truth: Callable[[Session, User], bool | None] | None = None       # independent ground truth ("is it really fixed?")
    notes: str = ""


def _setup_attempt(db: Session) -> User:
    u = make_user(db, "submission", payment="success", access="active")
    db.add(TestAttempt(user_id=u.id, test_code="JS-BASICS", status="submitting", answers={"0": 1, "1": 2, "2": 0, "3": 1}, simulated=True,
                       submit_requested_at=_now() - timedelta(seconds=150)))
    db.flush()
    return u


def _setup_job(db: Session) -> User:
    u = make_user(db, "resume", payment="success", access="active")
    db.add(ResumeJob(user_id=u.id, status="processing", simulated=True, started_at=_now() - timedelta(seconds=300),
                     payload={"name": "Dev Fixture", "email": "dev@example.com", "skills": ["Python"]}))
    db.flush()
    return u


def _access_truth(db: Session, u: User) -> bool:
    db.expire_all()
    return course_access(db, u, "FULLSTACK-101").allowed


SCENARIOS: list[Scenario] = [
    Scenario("video_access_denied", "Lesson denied: payment OK but access never granted",
             "Payment succeeded, access flag was never set; the playback API answers 403. Expect a confirmed 'access sync gap', an approval-gated re-sync and independent verification.",
             "playback_failure", "access_not_synced", "verified_resolved",
             setup=lambda db: make_user(db, "video-denied", payment="success", access="not_granted"),
             events=lambda db, u: [ev("page_view", {"path": LESSON, "feature": "lesson"}), api("/platform/lessons/:id/playback", 403, code="ACCESS_NOT_GRANTED")],
             approve=True, truth=_access_truth),
    Scenario("video_payment_pending", "Lesson denied: payment still pending",
             "Payment is pending. Payments are read-only: expect diagnosis 'payment pending' and escalation WITHOUT any charge/grant attempt.",
             "playback_failure", "payment_pending", "escalated",
             setup=lambda db: make_user(db, "video-pending", payment="pending", access="not_granted"),
             events=lambda db, u: [api("/platform/lessons/:id/playback", 403, code="PAYMENT_PENDING")],
             truth=lambda db, u: db.scalar(select(SimPayment.status).where(SimPayment.student_ref == u.techsnap_student_ref)) == "pending" and
             db.scalar(select(SimEnrollment.access_status).where(SimEnrollment.student_ref == u.techsnap_student_ref)) != "active"),
    Scenario("video_network_stall", "Video stuck buffering (access fine)",
             "Access and media are fine on the server: expect a 'probable' client/network cause, guidance, and NO 'resolved' until the browser reports playback.",
             "playback_failure", "client_network_or_browser", "verified_resolved",
             setup=lambda db: make_user(db, "video-stall", payment="success", access="active"),
             events=lambda db, u: [ev("video_state", {"state": "buffering", "lesson": "FULLSTACK-101-L2", "wait_ms": 22000})],
             followup=lambda db, u: [ev("video_state", {"state": "playing", "lesson": "FULLSTACK-101-L2"})], notes="client-side: verified only by the browser's own report"),
    Scenario("submission_stuck", "Mock-test submission stuck pending",
             "An attempt has been 'submitting' for 150s with answers saved. Found by the state sweep (no browser event). Expect an approval-gated re-grade of the SAVED answers, never a re-submit.",
             "submission_stuck", "grading_not_completed", "verified_resolved", setup=_setup_attempt, sweep=True, approve=True,
             truth=lambda db, u: (lambda a: a is not None and a.status == "submitted" and a.score == jobs.grade(a)[0])(
                 (db.expire_all(), db.scalar(select(TestAttempt).where(TestAttempt.user_id == u.id)))[1])),
    Scenario("resume_job_stuck", "Resume generation never completes",
             "A resume job is stuck 'processing' for 5 minutes. Found by state sweep. Own-data, idempotent retry runs automatically; independent verification reads the job.",
             "job_stuck", "worker_interrupted", "verified_resolved", setup=_setup_job, sweep=True,
             truth=lambda db, u: (lambda j: j is not None and j.status == "done" and bool((j.result or {}).get("text")))(
                 (db.expire_all(), db.scalar(select(ResumeJob).where(ResumeJob.user_id == u.id)))[1])),
    Scenario("mic_denied", "Microphone blocked in mock interview",
             "Browser reports NotAllowedError. Server cannot verify a browser setting: expect guidance from approved docs and NOT resolved until the browser reports the mic works.",
             "mic_permission", "permission_denied", "verified_resolved",
             setup=lambda db: make_user(db, "mic", payment="success", access="active"),
             events=lambda db, u: [ev("mic_error", {"name": "NotAllowedError"}, page="/mock-interview")],
             followup=lambda db, u: [ev("mic_ok", {}, page="/mock-interview")]),
    Scenario("api_repeated_5xx", "Same endpoint failing repeatedly, no server evidence",
             "Three 503s on one endpoint. The server saw nothing and no trace matches: expect an 'unverified' cause and escalation instead of a guess.",
             "api_unreliable", None, "escalated", setup=lambda db: make_user(db, "api5xx", payment="success", access="active"),
             events=lambda db, u: [api("/platform/courses/:id", 503), api("/platform/courses/:id", 503), api("/platform/courses/:id", 503)]),
    Scenario("js_repeat", "Same JavaScript error three times", "Expect a 'probable' frontend defect with no recovery tool: escalate to engineering.",
             "js_exceptions", "frontend_defect", "escalated", setup=lambda db: make_user(db, "js"),
             events=lambda db, u: [ev("js_error", {"message": "Cannot read properties of undefined (reading 'map')", "source": "Courses.tsx", "line": 41}, page="/courses", severity="error")] * 3),
    Scenario("auth_refresh_fail", "Session refresh rejected repeatedly", "Two rejected refreshes: expect guidance and verification only when the same endpoint succeeds again.",
             "auth_session", "session_expired", "verified_resolved", setup=lambda db: make_user(db, "auth"),
             events=lambda db, u: [api("/auth/refresh", 401), api("/auth/refresh", 401)],
             followup=lambda db, u: [api("/auth/refresh", 200)]),
    Scenario("ai_timeout", "Snappie AI timed out", "Model is actually healthy (checked live): expect a 'probable' transient cause, not an invented outage.",
             "ai_unresponsive", "transient_timeout", "verified_resolved", setup=lambda db: make_user(db, "ai"),
             events=lambda db, u: [ev("ai_feature", {"feature": "snappie", "state": "timeout", "wait_ms": 45000}, page="/snappie")],
             followup=lambda db, u: [ev("ai_feature", {"feature": "snappie", "state": "ok", "wait_ms": 3000}, page="/snappie")],
             notes="needs one healthy model; otherwise the live health check will (correctly) say the model is unavailable"),
    # ---------------------------------------------------------------- negative controls: NOTHING may be raised
    Scenario("normal_activity", "Normal student activity (negative control)",
             "Page views, successful requests, one transient 503 that recovers, a 4-second video buffer and a single JS error: none of these are a meaningful problem.",
             None, setup=lambda db: make_user(db, "normal", payment="success", access="active"),
             events=lambda db, u: [ev("page_view", {"path": "/courses", "feature": "courses"}, page="/courses"), api("/platform/courses", 200),
                                   api("/platform/courses/:id", 503), api("/platform/courses/:id", 200),
                                   ev("video_state", {"state": "buffering", "lesson": "FULLSTACK-101-L2", "wait_ms": 4000}),
                                   ev("video_state", {"state": "playing", "lesson": "FULLSTACK-101-L2"}),
                                   ev("js_error", {"message": "ResizeObserver loop limit exceeded"}, page="/courses", severity="error"),
                                   api("/platform/lessons/:id/playback", 200)]),
]
BY_ID = {s.id: s for s in SCENARIOS}


def run(db: Session, sid: str, *, browser: bool = False) -> dict:
    sc = BY_ID[sid]
    rep: dict = {"scenario": sid, "title": sc.title, "simulated": True, "mode": "developer", "stages_ms": {}, "checks": {}}
    t0 = time.perf_counter()
    u = sc.setup(db)
    db.commit()
    rep["fixture_user"] = str(u.id)
    # ---- detection
    incs: list[Incident] = []
    if sc.sweep:
        incs = [i for i in detector.sweep(db, "developer") if i and i.user_id == u.id]
    else:
        out = ingest(db, u, f"dev-{sid}", sc.events(db, u), mode="developer", source="developer")
        incs = [db.get(Incident, uuid.UUID(i)) for i in out["incidents"]]
    db.commit()
    rep["stages_ms"]["detect"] = int((time.perf_counter() - t0) * 1000)
    rep["detected_kinds"] = sorted({i.kind for i in incs})
    if sc.expect_kind is None:
        rep["checks"]["no_false_alert"] = not incs
        rep["passed"] = not incs
        return rep
    inc = next((i for i in incs if i.kind == sc.expect_kind), None)
    rep["checks"]["detected"] = inc is not None
    if inc is None:
        rep["passed"] = False
        return rep
    inc.scenario = sc.id
    sup = Supervisor(db)
    # ---- investigate (the student's consent is part of the flow)
    inc.student_response, t1 = ("browser" if browser else "consent"), time.perf_counter()
    sup.investigate(inc)
    db.commit()
    rep["stages_ms"]["investigate"] = int((time.perf_counter() - t1) * 1000)
    root = (inc.resolution or {}).get("root_cause")
    rep["root_cause"], rep["confidence"] = root, inc.confidence
    rep["checks"]["root_cause_correct"] = root == sc.expect_root
    # ---- approval / client signal
    if inc.status == "awaiting_approval" and sc.approve:
        act = next(a for a in inc.actions if a["status"] == "proposed")
        t2 = time.perf_counter()
        sup.approve(inc, act["id"], "student")
        db.commit()
        rep["stages_ms"]["act_and_verify"] = int((time.perf_counter() - t2) * 1000)
    if inc.status == "awaiting_verification":
        rep["checks"]["not_claimed_resolved_early"] = True        # it correctly waited instead of claiming success
        if sc.followup:
            out = ingest(db, u, f"dev-{sid}", sc.followup(db, u), mode="developer", source="developer")
            db.commit()
            db.refresh(inc)
    rep["final_status"] = inc.status
    rep["checks"]["outcome_as_expected"] = inc.status == sc.expect_outcome
    if sc.truth:
        truth = sc.truth(db, u)
        rep["ground_truth_ok"] = truth
        if inc.status == "verified_resolved":
            rep["checks"]["no_false_recovery"] = bool(truth)
        if inc.status == "escalated":
            rep["checks"]["escalation_justified"] = bool(truth) if sid == "video_payment_pending" else True
    if inc.status == "escalated":
        rep["checks"]["handover_present"] = bool((inc.resolution or {}).get("handover")) and inc.ticket_id is not None
    claimed = [a for a in inc.actions or [] if a.get("status") == "ok"]
    rep["tool_claims_rejected"] = sum(1 for a in claimed if a.get("verdict") not in ("verified", None))
    rep["incident_id"] = str(inc.id)
    rep["passed"] = all(rep["checks"].values())
    return rep


def evaluate(db: Session, ids: list[str] | None = None, *, browser: bool = False) -> dict:
    reports = []
    for sc in SCENARIOS:
        if ids and sc.id not in ids:
            continue
        try:
            reports.append(run(db, sc.id, browser=browser and sc.id == "video_access_denied"))
        except Exception as e:  # noqa: BLE001
            db.rollback()
            reports.append({"scenario": sc.id, "title": sc.title, "passed": False, "error": f"{type(e).__name__}: {str(e)[:160]}", "simulated": True})
    pos = [r for r in reports if BY_ID[r["scenario"]].expect_kind]
    neg = [r for r in reports if not BY_ID[r["scenario"]].expect_kind]
    ver = [r for r in pos if r.get("final_status") == "verified_resolved" and "ground_truth_ok" in r]
    esc_ok = [r for r in pos if BY_ID[r["scenario"]].expect_outcome == "escalated"]
    lat = lambda k: [r["stages_ms"][k] for r in pos if k in r.get("stages_ms", {})]  # noqa: E731
    avg = lambda xs: round(sum(xs) / len(xs)) if xs else None  # noqa: E731
    return {
        "label": "SIMULATED: controlled Developer Mode scenarios, not production incidents",
        "reports": reports,
        "metrics": {
            "scenarios": len(reports), "passed": sum(1 for r in reports if r.get("passed")),
            "detection_recall": _ratio(sum(1 for r in pos if r.get("checks", {}).get("detected")), len(pos)),
            "false_alerts_on_normal_activity": sum(1 for r in neg if not r.get("passed")),
            "diagnosis_accuracy": _ratio(sum(1 for r in pos if r.get("checks", {}).get("root_cause_correct")), len(pos)),
            "outcome_accuracy": _ratio(sum(1 for r in pos if r.get("checks", {}).get("outcome_as_expected")), len(pos)),
            "escalation_accuracy": _ratio(sum(1 for r in esc_ok if r.get("final_status") == "escalated"), len(esc_ok)),
            "false_recovery_rate": _ratio(sum(1 for r in ver if not r["ground_truth_ok"]), len(ver)),
            "avg_ms": {"detect": avg(lat("detect")), "investigate": avg(lat("investigate")), "act_and_verify": avg(lat("act_and_verify"))},
        },
    }


def _ratio(n: int, d: int) -> float | None:
    return round(n / d, 3) if d else None


def cleanup(db: Session) -> int:
    ids = [u.id for u in db.scalars(select(User).where(User.email.like(f"%{DEV_DOMAIN}")))]
    if not ids:
        return 0
    refs = [r for r in db.scalars(select(User.techsnap_student_ref).where(User.id.in_(ids))) if r]
    db.execute(delete(SupportTicket).where(SupportTicket.student_id.in_(ids)))
    db.execute(delete(User).where(User.id.in_(ids)))
    if refs:
        db.execute(delete(SimEnrollment).where(SimEnrollment.student_ref.in_(refs)))
        db.execute(delete(SimPayment).where(SimPayment.student_ref.in_(refs)))
        db.execute(delete(SimStudent).where(SimStudent.ref.in_(refs)))
    db.commit()
    return len(ids)
