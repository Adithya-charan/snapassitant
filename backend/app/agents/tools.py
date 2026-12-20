"""Allowlisted recovery tools. The LLM never gets a shell, SQL or production access: it can only *propose* one of
these named, typed tools, and the registry decides whether it may run.

Permission levels
  read_only          runs automatically
  low_risk           runs automatically after the student consented to the investigation; idempotent, own data only
  approval_required  runs only after an explicit approval (student, or staff); changes account/platform state
  forbidden          can never run. Payments, assessment submission, account edits, files, shell, SQL.

Every call - allowed, denied or timed out - is written to tool_audit."""
from __future__ import annotations

import logging
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import dataclass
from typing import Callable

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select

from app.agents.schemas import ActionResult, ProposedAction
from app.db.models import Incident, ResumeJob, SimEnrollment, SimPayment, TelemetryEvent, TestAttempt, ToolAudit, User
from app.db.session import SessionLocal
from app.llm import router as llm
from app.monitoring.sanitize import mask
from app.platform import jobs

log = logging.getLogger(__name__)
_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="tool")
DEV_DOMAIN = "@dev-fixture.example.com"


class ToolRefused(Exception):
    """The tool's own safety check declined (e.g. payment not confirmed)."""


class SyncAccessIn(BaseModel):
    course_code: str = Field(min_length=1, max_length=64)


class JobIn(BaseModel):
    job_id: uuid.UUID


class AttemptIn(BaseModel):
    attempt_id: uuid.UUID


class ModelIn(BaseModel):
    provider_id: str = Field(max_length=32)


class LessonIn(BaseModel):
    lesson_id: str | None = Field(default=None, max_length=64)
    facts: dict = Field(default_factory=dict)          # what the student's page reported (already sanitised); never trusted as verified


@dataclass(frozen=True)
class Tool:
    name: str
    permission: str
    description: str
    input: type[BaseModel]
    run: Callable[[uuid.UUID, BaseModel], dict]    # (user_id, validated input) -> output ; owns its DB session
    timeout_s: float = 10.0


def _sync_access(user_id, i: SyncAccessIn) -> dict:
    with SessionLocal() as db:
        user = db.get(User, user_id)
        ref = user.techsnap_student_ref if user else None
        if not ref:
            raise ToolRefused("No platform record for this student")
        pay = db.scalar(select(SimPayment).where(SimPayment.student_ref == ref, SimPayment.course_code == i.course_code)
                        .order_by(SimPayment.paid_at.desc()))
        if not pay or pay.status != "success":       # payments are read-only evidence: never grant on pending/failed
            raise ToolRefused(f"Payment is '{pay.status if pay else 'missing'}', not 'success'; access will not be granted")
        enr = db.scalar(select(SimEnrollment).where(SimEnrollment.student_ref == ref, SimEnrollment.course_code == i.course_code))
        before = enr.access_status if enr else None
        if enr is None:
            db.add(SimEnrollment(student_ref=ref, course_code=i.course_code, access_status="active"))
        else:
            enr.access_status = "active"
        db.commit()
        return {"course": i.course_code, "access_before": before, "access_after": "active", "simulated_platform": True}


def _retry_resume(user_id, i: JobIn) -> dict:
    with SessionLocal() as db:
        j = db.get(ResumeJob, i.job_id)
        if not j or j.user_id != user_id:
            raise ToolRefused("Job not found for this student")
        if j.status == "done":
            return {"job_id": str(j.id), "status": "done", "note": "already finished"}
        if j.attempts >= 3:
            raise ToolRefused("Retried too many times already")
        j.status, j.attempts, j.error, j.started_at = "queued", j.attempts + 1, None, None
        db.commit()
        jobs.start_resume(j.id)
        return {"job_id": str(j.id), "status": "queued", "attempt": j.attempts}


def _requeue_grading(user_id, i: AttemptIn) -> dict:
    with SessionLocal() as db:
        a = db.get(TestAttempt, i.attempt_id)
        if not a or a.user_id != user_id:
            raise ToolRefused("Attempt not found for this student")
        if a.status != "submitting":
            raise ToolRefused(f"Attempt is '{a.status}'; only a pending submission can be re-queued")
        jobs.start_grading(a.id)           # re-runs grading of the answers ALREADY saved; never changes or submits answers
        return {"attempt_id": str(a.id), "status": "grading_requeued", "answers_saved": len(a.answers or {})}


def _set_model(user_id, i: ModelIn) -> dict:
    reg = llm.registry()
    if i.provider_id not in reg or not reg[i.provider_id].configured:
        raise ToolRefused("That model is not configured")
    with SessionLocal() as db:
        u = db.get(User, user_id)
        before, u.model_pref = u.model_pref, i.provider_id
        db.commit()
        return {"model_before": before, "model_after": i.provider_id}


def _inspect_lesson(user_id, i: LessonIn) -> dict:
    """READ-ONLY. Re-checks, on the server, everything that can be checked about a lesson's video: the catalogue record, whether this
    student may play it, which file every lesson actually streams, and what the student's own (consented) telemetry recorded."""
    from datetime import datetime, timedelta, timezone

    from app.platform import catalog as cat
    from app.platform import media
    from app.platform.access import course_access

    out: dict = {"lesson": None, "access": None, "media": {}, "client": i.facts or {}, "route": None, "telemetry": None, "incidents": []}
    with SessionLocal() as db:
        user = db.get(User, user_id)
        hit = cat.LESSON_INDEX.get(i.lesson_id or "")
        if hit:
            code, l = hit
            c = cat.COURSE_BY_CODE[code]
            out["lesson"] = {"id": l["id"], "title": l["title"], "minutes": l["minutes"], "preview": bool(l.get("preview")),
                             "course_code": code, "course_title": c["title"], "lessons_in_course": c["lesson_count"]}
            if l.get("preview"):
                out["access"] = {"allowed": True, "code": "PREVIEW", "message": "Free preview lesson"}
            else:
                a = course_access(db, user, code)
                out["access"] = {"allowed": a.allowed, "code": a.code, "message": a.message}
        # which file does each lesson stream? (same resolver the streaming endpoint uses)
        files: dict[str, int] = {}
        for lid in cat.LESSON_INDEX:
            files[str(media.asset_for(lid))] = files.get(str(media.asset_for(lid)), 0) + 1
        first = next(iter(files)) if files else None
        d = media.describe(media.asset_for(i.lesson_id) if hit else media.ASSET)
        out["media"] = {"lessons_checked": len(cat.LESSON_INDEX), "courses": len(cat.COURSES), "distinct_files": len(files),
                        "same_for_all": len(files) == 1, "demo_flag": media.is_demo(i.lesson_id) if hit else None,
                        "exists": d["exists"], "size_bytes": d["size_bytes"], "sha256": d["sha256"], "first_file": first and first.split("assets")[-1].strip("\\/")}
        if hit and i.facts.get("lesson"):
            out["route"] = {"reported_lesson": i.facts.get("lesson"), "matches": i.facts.get("lesson") == i.lesson_id}
        # the student's own recent events (only exist if they consented to monitoring)
        since = datetime.now(timezone.utc) - timedelta(minutes=15)
        evs = list(db.scalars(select(TelemetryEvent).where(TelemetryEvent.user_id == user_id, TelemetryEvent.mode == "production",
                                                            TelemetryEvent.occurred_at >= since, TelemetryEvent.kind.in_(["video_state", "api_request"]))
                              .order_by(TelemetryEvent.occurred_at.desc()).limit(60)))
        lesson_evs = [e for e in evs if (e.payload or {}).get("lesson") == i.lesson_id or "/lessons/" in str((e.payload or {}).get("path", ""))]
        vs = [e for e in lesson_evs if e.kind == "video_state"]
        out["telemetry"] = {"consented": bool(user and user.diagnostics_consent), "events_15m": len(lesson_evs),
                            "video_errors": sum(1 for e in vs if (e.payload or {}).get("state") == "error"),
                            "buffering_events": sum(1 for e in vs if (e.payload or {}).get("state") == "buffering"),
                            "api_errors": sum(1 for e in lesson_evs if e.kind == "api_request" and int((e.payload or {}).get("status", 0)) >= 400 or
                                              (e.kind == "api_request" and (e.payload or {}).get("network_error"))),
                            "last_video_state": (vs[0].payload or {}).get("state") if vs else None}
        for inc in db.scalars(select(Incident).where(Incident.user_id == user_id, Incident.mode == "production",
                                                      Incident.status.notin_(["verified_resolved", "dismissed"])).order_by(Incident.created_at.desc()).limit(5)):
            if "video" in (inc.kind or "") or "lesson" in (inc.page or "") or "video" in (inc.title or "").lower():
                out["incidents"].append({"id": str(inc.id), "title": inc.title[:120], "status": inc.status})
    return out


TOOLS: dict[str, Tool] = {t.name: t for t in [
    Tool("inspect_lesson_playback", "read_only", "Read-only server-side check of a lesson's video: catalogue record, student's access, the file every lesson streams, own telemetry",
         LessonIn, _inspect_lesson),
    Tool("sync_enrollment_access", "approval_required", "Grant course access when payment is confirmed but access was never granted",
         SyncAccessIn, _sync_access),
    Tool("retry_resume_job", "low_risk", "Re-run the student's own stuck or failed resume generation", JobIn, _retry_resume),
    Tool("requeue_grading", "approval_required", "Re-run grading of an already-submitted attempt using the saved answers", AttemptIn, _requeue_grading),
    Tool("set_model_preference", "approval_required", "Switch the student's assistant model to one that is currently healthy", ModelIn, _set_model),
]}

FORBIDDEN = {
    "retry_payment": "Payments are read-only for the assistant; charges are never retried automatically.",
    "submit_assessment": "Student answers are never submitted by the assistant.",
    "modify_account_details": "Account details can only be changed by the student or an authorised human.",
    "delete_file": "Uploading or deleting files is not permitted.",
    "run_shell": "No shell access.",
    "run_sql": "No direct database access.",
}


def _audit(db, incident: Incident | None, tool: str, permission: str, status: str, actor: str, inputs: dict, output: dict | None, ms: int,
           user_id: uuid.UUID | None = None) -> None:
    db.add(ToolAudit(incident_id=incident.id if incident else None, user_id=incident.user_id if incident else user_id, tool=tool, permission=permission,
                     status=status, actor=actor, input={k: mask(v, 120) for k, v in inputs.items()}, output=output, duration_ms=ms,
                     mode=incident.mode if incident else "production"))
    db.flush()


def run_read_only(db, user: User, tool_name: str, inputs: dict, *, actor: str = "assistant") -> tuple[str, dict]:
    """Run a READ-ONLY tool for the student who is asking (no incident needed). Anything that is not read_only is refused here.
    Every call, allowed or not, is written to tool_audit. Returns (status, output)."""
    t0 = time.perf_counter()
    tool = TOOLS.get(tool_name)
    if tool is None or tool.permission != "read_only":
        _audit(db, None, tool_name, tool.permission if tool else "unknown", "denied", actor, inputs, {"reason": "Not a read-only allowlisted tool"}, 0, user.id)
        return "denied", {"reason": "Not a read-only allowlisted tool"}
    try:
        payload = tool.input.model_validate(inputs)
    except ValidationError as e:
        _audit(db, None, tool_name, tool.permission, "error", actor, inputs, {"reason": f"Invalid input: {str(e)[:120]}"}, 0, user.id)
        return "error", {"reason": "Invalid input"}
    fut = _pool.submit(tool.run, user.id, payload)
    try:
        out = fut.result(timeout=tool.timeout_s)
        status = "ok"
    except FutureTimeout:
        out, status = {"reason": f"Timed out after {tool.timeout_s}s"}, "timeout"
    except Exception as e:  # noqa: BLE001
        log.exception("read-only tool %s failed", tool_name)
        out, status = {"reason": f"{type(e).__name__}: {str(e)[:120]}"}, "error"
    _audit(db, None, tool_name, tool.permission, status, actor, {"lesson_id": inputs.get("lesson_id")}, {k: v for k, v in out.items() if k in ("media", "access", "lesson", "reason")},
           int((time.perf_counter() - t0) * 1000), user.id)
    return status, out


def execute(db, incident: Incident, action: ProposedAction, *, approved: bool, actor: str = "agent") -> ActionResult:
    t0 = time.perf_counter()
    ms = lambda: int((time.perf_counter() - t0) * 1000)  # noqa: E731

    def done(status: str, out: dict, perm: str, claims: bool = False) -> ActionResult:
        _audit(db, incident, action.tool, perm, status, actor, action.inputs, out, ms())
        return ActionResult(action_id=action.id, tool=action.tool, status=status, output=out, claims_success=claims)

    if action.tool in FORBIDDEN:
        return done("denied", {"reason": FORBIDDEN[action.tool]}, "forbidden")
    tool = TOOLS.get(action.tool)
    if tool is None:
        return done("denied", {"reason": "Tool is not on the allowlist"}, "unknown")
    user = db.get(User, incident.user_id) if incident.user_id else None
    if user is None:
        return done("denied", {"reason": "Incident has no owning student"}, tool.permission)
    is_dev_user = user.email.endswith(DEV_DOMAIN)
    if (incident.mode == "developer") != is_dev_user:  # Developer Mode may only touch fixtures; Production never touches them
        return done("denied", {"reason": "Mode/data mismatch: developer tools may only act on developer fixtures"}, tool.permission)
    if tool.permission == "approval_required" and not approved:
        return done("awaiting_approval", {"reason": "Needs the student's approval"}, tool.permission)
    try:
        payload = tool.input.model_validate(action.inputs)
    except ValidationError as e:
        return done("error", {"reason": f"Invalid input: {str(e)[:120]}"}, tool.permission)
    fut = _pool.submit(tool.run, user.id, payload)
    try:
        out = fut.result(timeout=tool.timeout_s)
        return done("ok", out, tool.permission, claims=True)
    except FutureTimeout:
        return done("timeout", {"reason": f"Timed out after {tool.timeout_s}s"}, tool.permission)
    except ToolRefused as e:
        return done("denied", {"reason": str(e)}, tool.permission)
    except Exception as e:  # noqa: BLE001
        log.exception("tool %s failed", tool.name)
        return done("error", {"reason": f"{type(e).__name__}: {str(e)[:120]}"}, tool.permission)
