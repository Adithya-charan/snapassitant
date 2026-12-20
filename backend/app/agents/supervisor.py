"""Supervisor Agent: runs  Observe -> Diagnose -> Retrieve knowledge -> Decide -> Check permissions -> Act -> Verify -> Resolve | Escalate.

It owns the incident state machine and delegates every responsibility to a specialist:
  context / diagnostic / knowledge / browser / resolution / verification / escalation.
Decisions are deterministic code. A language model is used only for (a) optional, clearly-labelled extra
hypotheses in the Diagnostic agent and (b) wording elsewhere; it never selects or approves an action."""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.agents.bus import Bus
from app.agents.diagnostic import DiagnosticAgent
from app.agents.schemas import (ActionPlan, ActionResult, BrowserEvidence, BrowserRequest, ContextRequest, DiagnoseRequest, Diagnosis, HandoverRequest,
                                KnowledgeRequest, PlanRequest, ProposedAction, VerifyRequest)
from app.agents.specialists import ContextAgent, EscalationAgent, KnowledgeAgent, ResolutionAgent, VerificationAgent
from app.browser.agent import BrowserAgent
from app.db.models import Incident, User
from app.monitoring import incidents as inc_svc

log = logging.getLogger(__name__)
MAX_FIX_ATTEMPTS = 2     # after two verified-failed fixes the incident goes to a human (per-incident counter, not per chat)
BROWSER_KINDS = {"playback_failure", "access_mismatch"}
SIGNALS = {"mic_ok": "mic_ok", "api_ok": "api_ok", "ai_ok": "ai_ok", "video_ok": "video_ok"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Supervisor:
    def __init__(self, db: Session):
        self.db = db
        self.context, self.diagnostic, self.knowledge = ContextAgent(), DiagnosticAgent(), KnowledgeAgent()
        self.browser, self.resolution = BrowserAgent(), ResolutionAgent()
        self.verification, self.escalation = VerificationAgent(), EscalationAgent()

    # ------------------------------------------------------------------ public flow
    def investigate(self, inc: Incident) -> Incident:
        db = self.db
        inc.status = "investigating"
        bus = Bus(db, inc.id, "investigate")
        try:
            ctx = self.context(bus, ContextRequest(incident_id=str(inc.id)))
            ev = self._browser(bus, inc, ctx) if inc.student_response == "browser" and inc.kind in BROWSER_KINDS and ctx.subject.lesson_id else None
            diag: Diagnosis = self.diagnostic(bus, DiagnoseRequest(context=ctx, browser=ev))
            self._save_diagnosis(inc, diag)
            know = self.knowledge(bus, KnowledgeRequest(query=inc.title, kind=inc.kind, root_cause=diag.root_cause))
            inc.knowledge = [c.model_dump() for c in know.citations]
            plan: ActionPlan = self.resolution(bus, PlanRequest(context=ctx, diagnosis=diag, knowledge=know))
            res = dict(inc.resolution or {})
            res.update({"root_cause": diag.root_cause, "guidance": plan.guidance or (know.guidance if know.grounded else None), "plan_reason": plan.reason,
                        "diagnosis": diag.model_dump(mode="json")})
            inc.resolution = res
            if diag.root_cause == "already_completed":
                return self._verify(bus, inc, None)
            if plan.escalate:
                return self._escalate(bus, inc, plan.reason)
            if plan.actions:
                act = plan.actions[0]
                inc.actions = list(inc.actions or []) + [{**act.model_dump(), "status": "proposed", "proposed_at": _now()}]
                if act.requires_approval:
                    inc.status = "awaiting_approval"
                    bus.finish("waiting", {"awaiting": act.id})
                    return inc
                return self._act(bus, inc, act, approved=True, actor="agent")
            inc.status = "awaiting_verification"
            bus.finish("waiting", {"guidance_only": True})
            return inc
        except Exception:
            bus.finish("error")
            raise

    def approve(self, inc: Incident, action_id: str, actor: str = "student") -> Incident:
        pending = next((a for a in (inc.actions or []) if a["id"] == action_id and a["status"] == "proposed"), None)
        if pending is None:
            raise ValueError("No such pending action")
        if inc.status != "awaiting_approval":
            raise ValueError(f"Incident is '{inc.status}', not awaiting approval")
        bus = Bus(self.db, inc.id, "act")
        act = ProposedAction(**{k: pending[k] for k in ProposedAction.model_fields})
        return self._act(bus, inc, act, approved=True, actor=actor)

    def decline(self, inc: Incident, action_id: str) -> Incident:
        inc.actions = [({**a, "status": "declined"} if a["id"] == action_id else a) for a in (inc.actions or [])]
        bus = Bus(self.db, inc.id, "escalate")
        return self._escalate(bus, inc, "Student declined the proposed recovery action.")

    def signal(self, inc: Incident, signal: str) -> Incident:
        if inc.status != "awaiting_verification":
            return inc
        bus = Bus(self.db, inc.id, "verify")
        return self._verify(bus, inc, None, client_signal=signal)

    def escalate(self, inc: Incident, reason: str) -> Incident:
        return self._escalate(Bus(self.db, inc.id, "escalate"), inc, reason)

    def recheck(self, inc: Incident) -> Incident:
        """Student/staff asks 'is it fixed now?': re-runs only the independent verification."""
        return self._verify(Bus(self.db, inc.id, "verify"), inc, None)

    # ------------------------------------------------------------------ steps
    def _browser(self, bus: Bus, inc: Incident, ctx) -> BrowserEvidence:
        ev = self.browser(bus, BrowserRequest(user_id=ctx.user_id, incident_id=str(inc.id), lesson_id=ctx.subject.lesson_id, screenshot=True))
        inc_svc.add_evidence(inc, {"type": "browser", "at": _now(), "available": ev.available, "summary": self._browser_summary(ev), "video": ev.video,
                                   "failed_requests": ev.failed_requests, "console_errors": ev.console_errors, "screenshot_id": ev.screenshot_id,
                                   "actions": ev.actions})
        return ev

    @staticmethod
    def _browser_summary(ev: BrowserEvidence) -> str:
        if not ev.available:
            return f"Browser inspection unavailable: {ev.reason}"
        v = ev.video or {}
        return (f"Opened {ev.url}; video readyState={v.get('ready_state')} error={v.get('error')}; "
                f"{len(ev.failed_requests)} failed request(s); {len(ev.console_errors)} console error(s)" + (f"; page says: {ev.reason}" if ev.reason else ""))

    def _save_diagnosis(self, inc: Incident, diag: Diagnosis) -> None:
        inc.hypotheses = [h.model_dump() for h in diag.hypotheses]
        inc.confidence, inc.scope = diag.confidence, diag.scope
        for c in diag.checks:
            inc_svc.add_evidence(inc, {"type": "check", "at": _now(), **c.model_dump()}, cap=60)

    def _act(self, bus: Bus, inc: Incident, act: ProposedAction, *, approved: bool, actor: str) -> Incident:
        res: ActionResult = self.resolution.execute(bus, inc, act, approved, actor)
        inc.actions = [({**a, "status": res.status, "result": res.output, "executed_at": _now(), "actor": actor} if a["id"] == act.id else a) for a in inc.actions]
        if res.status == "awaiting_approval":
            inc.status = "awaiting_approval"
            return inc
        return self._verify(bus, inc, res, action=act)

    def _verify(self, bus: Bus, inc: Incident, result: ActionResult | None, *, action: ProposedAction | None = None, client_signal: str | None = None) -> Incident:
        ctx = self.context(bus, ContextRequest(incident_id=str(inc.id)))
        diag = Diagnosis.model_validate((inc.resolution or {}).get("diagnosis")) if (inc.resolution or {}).get("diagnosis") else \
            Diagnosis(hypotheses=[], checks=[], confidence="unresolved", scope="unknown", root_cause=None)
        ev = None
        if result and result.status == "ok" and inc.student_response == "browser" and inc.kind in BROWSER_KINDS and ctx.subject.lesson_id:
            ev = self._browser(bus, inc, ctx)       # independent look at the real page AFTER the fix
        ver = self.verification(bus, VerifyRequest(context=ctx, diagnosis=diag, result=result, client_signal=client_signal, browser=ev))
        for c in ver.checks:
            inc_svc.add_evidence(inc, {"type": "check", "phase": "verification", "at": _now(), **c.model_dump()}, cap=60)
        res = dict(inc.resolution or {})
        res.update({"verdict": ver.verdict, "verification_reasons": ver.reasons})
        if action is not None:
            inc.attempts = list(inc.attempts or []) + [{"tool": action.tool, "label": action.label, "verdict": ver.verdict, "reasons": ver.reasons, "at": _now()}]
            inc.actions = [({**a, "verdict": ver.verdict} if a["id"] == action.id else a) for a in inc.actions]
        inc.resolution = res
        bus.send("verification", "supervisor", "Decision", {"verdict": ver.verdict, "reasons": ver.reasons})
        if ver.verdict == "verified":
            inc.status, inc.notify_student = "verified_resolved", True
            bus.finish("ok", {"verdict": "verified"})
            return inc
        if ver.verdict == "failed":
            failed_fixes = sum(1 for a in inc.attempts if a.get("verdict") == "failed")
            if failed_fixes >= MAX_FIX_ATTEMPTS:
                return self._escalate(bus, inc, f"{failed_fixes} recovery attempts failed verification.")
            return self._escalate(bus, inc, "The recovery did not fix the problem: " + "; ".join(ver.reasons))
        inc.status = "awaiting_verification"          # inconclusive is NEVER reported as resolved
        bus.finish("waiting", {"verdict": "inconclusive"})
        return inc

    def _escalate(self, bus: Bus, inc: Incident, reason: str) -> Incident:
        h = self.escalation(bus, HandoverRequest(incident_id=str(inc.id), reason=reason))
        res = dict(inc.resolution or {})
        res.update({"escalation_reason": reason, "handover": h.model_dump(mode="json")})
        inc.resolution = res
        inc.status, inc.notify_student = "escalated", True
        bus.finish("escalated", {"reason": reason})
        return inc


# --------------------------------------------------------------------------- passive verification signals
# A client-side problem (microphone, expired session, slow AI, video stall) cannot be verified from the server, so the
# fix is only accepted after the student's own browser reports success. Such verdicts say so in their reasons.
KIND_SIGNAL = {"mic_permission": "mic_ok", "ai_unresponsive": "ai_ok", "playback_failure": "video_ok", "api_unreliable": "api_ok", "auth_session": "api_ok"}


def _event_signal(ev) -> tuple[str | None, str | None]:
    p = ev.payload or {}
    if ev.kind == "mic_ok":
        return "mic_ok", None
    if ev.kind == "ai_feature" and p.get("state") == "ok":
        return "ai_ok", p.get("feature")
    if ev.kind == "video_state" and p.get("state") == "playing":
        return "video_ok", None
    if ev.kind == "api_request" and 200 <= int(p.get("status", 0) or 0) < 400:
        return "api_ok", p.get("path")
    return None, None


def apply_signals(db: Session, user: User, events: list, mode: str) -> None:
    from sqlalchemy import select
    waiting = list(db.scalars(select(Incident).where(Incident.user_id == user.id, Incident.mode == mode, Incident.status == "awaiting_verification")))
    if not waiting:
        return
    sup = Supervisor(db)
    for ev in events:
        sig, detail = _event_signal(ev)
        if not sig:
            continue
        for inc in waiting:
            if inc.status != "awaiting_verification" or KIND_SIGNAL.get(inc.kind) != sig:
                continue
            target = inc.fingerprint.split(":", 1)[-1]
            if inc.kind == "api_unreliable" and detail != target:
                continue            # the SAME endpoint has to work again
            if inc.kind == "ai_unresponsive" and detail not in (None, target):
                continue
            sup.signal(inc, sig)
