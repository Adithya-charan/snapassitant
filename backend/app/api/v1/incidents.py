"""Incidents: student-facing consent/approval flow and staff-facing evidence views."""
from __future__ import annotations

import logging
import threading
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.supervisor import Supervisor
from app.api.v1.common import staff
from app.db.models import AgentMessageRow, AgentRun, BrowserSession, Incident, ToolAudit, User
from app.db.session import SessionLocal, get_db
from app.deps import current_user

router = APIRouter(prefix="/incidents", tags=["incidents"])
log = logging.getLogger(__name__)

STEPS = ["Detected", "Investigating", "Cause found", "Fix", "Verified"]


def _own(db: Session, inc_id: uuid.UUID, user: User) -> Incident:
    inc = db.get(Incident, inc_id)
    if not inc or (user.role == "student" and inc.user_id != user.id):
        raise HTTPException(404, "Not found")
    return inc


def _root_label(inc: Incident) -> str | None:
    h = next((h for h in inc.hypotheses or [] if h["status"] == "confirmed"), None) or next((h for h in inc.hypotheses or [] if h["status"] == "probable"), None)
    return h["label"] if h else None


def student_view(inc: Incident) -> dict:
    res = inc.resolution or {}
    proposed = next((a for a in reversed(inc.actions or []) if a["status"] == "proposed"), None)
    msg = {
        "detected": f"We noticed a problem: {inc.title.lower()}. Would you like us to look into it? Nothing is changed without your say-so.",
        "investigating": "Looking into it now…",
        "awaiting_approval": f"We found the likely cause: {_root_label(inc) or 'a problem on our side'}. " + (f"We can fix it: {proposed['label']}. {proposed['reason']}" if proposed else ""),
        "awaiting_verification": (res.get("guidance") or "Please try the steps below.") + "  We'll confirm it works before calling it fixed.",
        "verified_resolved": "Fixed and verified: " + "; ".join(res.get("verification_reasons") or ["checked independently"]),
        "escalated": "We couldn't fix this automatically, so a support agent has everything we found. You won't need to explain it again.",
        "dismissed": "Dismissed.", "unresolved": "We couldn't finish the investigation.",
    }.get(inc.status, inc.status)
    stage = {"detected": 0, "investigating": 1, "awaiting_approval": 3, "awaiting_verification": 3, "verified_resolved": 4, "escalated": 4}.get(inc.status, 1)
    return {"id": str(inc.id), "kind": inc.kind, "title": inc.title, "status": inc.status, "message": msg, "confidence": inc.confidence, "scope": inc.scope,
            "root_cause": _root_label(inc), "occurrences": inc.occurrences, "page": inc.page, "steps": [{"label": s, "done": i < stage, "current": i == stage} for i, s in enumerate(STEPS)],
            "proposed_action": ({k: proposed[k] for k in ("id", "label", "reason", "requires_approval")} if proposed else None),
            "citations": inc.knowledge or [], "student_response": inc.student_response, "ticket_id": str(inc.ticket_id) if inc.ticket_id else None,
            "mode": inc.mode, "simulated": inc.mode == "developer", "updated_at": inc.updated_at}


def staff_view(db: Session, inc: Incident) -> dict:
    runs = db.scalars(select(AgentRun).where(AgentRun.incident_id == inc.id).order_by(AgentRun.started_at)).all()
    trace = []
    for r in runs:
        msgs = db.scalars(select(AgentMessageRow).where(AgentMessageRow.run_id == r.id).order_by(AgentMessageRow.seq)).all()
        trace.append({"run": str(r.id), "phase": r.phase, "status": r.status, "started_at": r.started_at,
                      "messages": [{"seq": m.seq, "from": m.sender, "to": m.recipient, "type": m.type, "payload": m.payload} for m in msgs]})
    audit = db.scalars(select(ToolAudit).where(ToolAudit.incident_id == inc.id).order_by(ToolAudit.created_at)).all()
    student = db.get(User, inc.user_id) if inc.user_id else None
    return {**student_view(inc), "student": {"id": str(student.id), "name": student.name, "ref": student.techsnap_student_ref} if student else None,
            "fingerprint": inc.fingerprint, "severity": inc.severity, "activity": inc.activity, "first_seen": inc.first_seen, "last_seen": inc.last_seen,
            "hypotheses": inc.hypotheses, "evidence": inc.evidence, "actions": inc.actions, "attempts": inc.attempts, "resolution": inc.resolution,
            "trace_ids": inc.trace_ids, "scenario": inc.scenario, "agent_trace": trace,
            "tool_audit": [{"tool": a.tool, "permission": a.permission, "status": a.status, "actor": a.actor, "ms": a.duration_ms, "output": a.output, "at": a.created_at} for a in audit],
            "has_screenshot": any(e.get("screenshot_id") for e in inc.evidence or [])}


def _bg(fn, inc_id: uuid.UUID, *args) -> None:
    """Run a supervisor step on its own DB session so the HTTP request returns immediately and the UI polls."""
    def work():
        with SessionLocal() as db:
            inc = db.get(Incident, inc_id)
            try:
                fn(Supervisor(db), inc, *args)
                db.commit()
            except Exception:  # noqa: BLE001
                log.exception("incident step failed")
                db.rollback()
                inc = db.get(Incident, inc_id)
                inc.status = "unresolved"
                db.commit()
    threading.Thread(target=work, daemon=True).start()


@router.get("/mine")
def mine(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Incident).where(Incident.user_id == user.id, Incident.notify_student.is_(True), Incident.mode == "production",
                                             Incident.status != "dismissed").order_by(Incident.updated_at.desc()).limit(10)).all()
    return {"items": [student_view(i) for i in rows]}


class RespondIn(BaseModel):
    response: str          # consent | browser | dismiss


@router.post("/{inc_id}/respond")
def respond(inc_id: uuid.UUID, body: RespondIn, wait: bool = Query(False), user: User = Depends(current_user), db: Session = Depends(get_db)):
    inc = _own(db, inc_id, user)
    if body.response not in ("consent", "browser", "dismiss"):
        raise HTTPException(422, "Unknown response")
    if body.response == "dismiss":
        inc.student_response, inc.status = "dismissed", "dismissed"
        db.commit()
        return student_view(inc)
    if inc.status != "detected":
        return student_view(inc)
    inc.student_response, inc.status = body.response, "investigating"
    db.commit()
    if wait:
        Supervisor(db).investigate(inc)
        db.commit()
    else:
        _bg(lambda sup, i: sup.investigate(i), inc.id)
    return student_view(inc)


class ApproveIn(BaseModel):
    action_id: str


@router.post("/{inc_id}/approve")
def approve(inc_id: uuid.UUID, body: ApproveIn, wait: bool = Query(False), user: User = Depends(current_user), db: Session = Depends(get_db)):
    inc = _own(db, inc_id, user)
    if inc.status != "awaiting_approval":
        raise HTTPException(409, "Nothing is waiting for approval")
    actor = "student" if user.role == "student" else "staff"
    if wait:
        Supervisor(db).approve(inc, body.action_id, actor)
        db.commit()
    else:
        _bg(lambda sup, i, a, who: sup.approve(i, a, who), inc.id, body.action_id, actor)
    return student_view(inc)


@router.post("/{inc_id}/decline")
def decline(inc_id: uuid.UUID, body: ApproveIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    inc = _own(db, inc_id, user)
    if inc.status != "awaiting_approval":
        raise HTTPException(409, "Nothing is waiting for approval")
    Supervisor(db).decline(inc, body.action_id)
    db.commit()
    return student_view(inc)


@router.post("/{inc_id}/recheck")
def recheck(inc_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    inc = _own(db, inc_id, user)
    if inc.status != "awaiting_verification":
        return student_view(inc)
    Supervisor(db).recheck(inc)
    db.commit()
    return student_view(inc)


@router.post("/{inc_id}/escalate")
def escalate(inc_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    inc = _own(db, inc_id, user)
    if inc.status in ("escalated", "verified_resolved"):
        return student_view(inc)
    Supervisor(db).escalate(inc, "Student asked for a human.")
    db.commit()
    return student_view(inc)


# ----------------------------------------------------------------- staff
@router.get("")
def list_incidents(status: str | None = None, mode: str | None = None, kind: str | None = None, limit: int = 100,
                   _: User = Depends(staff), db: Session = Depends(get_db)):
    q = select(Incident)
    if status:
        q = q.where(Incident.status == status)
    if mode:
        q = q.where(Incident.mode == mode)
    if kind:
        q = q.where(Incident.kind == kind)
    rows = db.scalars(q.order_by(Incident.updated_at.desc()).limit(min(limit, 200))).all()
    names = {u.id: u.name for u in db.scalars(select(User).where(User.id.in_([r.user_id for r in rows if r.user_id])))} if rows else {}
    return {"items": [{**student_view(r), "student_name": names.get(r.user_id), "kind": r.kind, "severity": r.severity, "scenario": r.scenario} for r in rows]}


@router.get("/{inc_id}/full")
def full(inc_id: uuid.UUID, _: User = Depends(staff), db: Session = Depends(get_db)):
    return staff_view(db, _own(db, inc_id, _))


@router.get("/{inc_id}/screenshot")
def screenshot(inc_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    inc = _own(db, inc_id, user)
    sess = db.scalar(select(BrowserSession).where(BrowserSession.incident_id == inc.id, BrowserSession.screenshot_path.is_not(None)).order_by(BrowserSession.consent_at.desc()))
    if not sess or not sess.screenshot_path:
        raise HTTPException(404, "No screenshot")
    return FileResponse(sess.screenshot_path, media_type="image/png")
