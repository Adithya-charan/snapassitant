"""Context, Knowledge, Resolution, Verification and Escalation agents."""
from __future__ import annotations

import re
import time
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.agents import checks as C
from app.agents import tools
from app.agents.bus import Agent, Bus
from app.agents.schemas import (ActionPlan, ActionResult, Citation, CheckResult, ContextRequest, Handover, HandoverRequest, IncidentContext,
                                KnowledgeRequest, KnowledgeResult, PlanRequest, ProposedAction, Subject, Verification, VerifyRequest)
from app.config import get_settings
from app.db.models import (Conversation, ConversationSummary, Incident, Issue, Message, ResumeJob, TelemetryEvent, TestAttempt, User)
from app.escalation import service as esc_svc
from app.llm import router as llm
from app.memory import ledger
from app.platform import jobs
from app.platform.access import course_access
from app.platform.catalog import LESSON_INDEX
from app.platform.access import ensure_student_ref  # noqa: F401
from app.rag.embeddings import EmbeddingError
from app.rag.retriever import retrieve
from app.platform.catalog import COURSE_BY_CODE  # noqa: F401


# ===================================================================================== Context
class ContextAgent(Agent):
    name = "context"

    def run(self, bus: Bus, req: ContextRequest) -> IncidentContext:
        db = bus.db
        inc = db.get(Incident, uuid.UUID(req.incident_id))
        user = db.get(User, inc.user_id)
        since = datetime.now(timezone.utc) - timedelta(minutes=20)
        evs = list(db.scalars(select(TelemetryEvent).where(TelemetryEvent.user_id == user.id, TelemetryEvent.mode == inc.mode,
                                                           TelemetryEvent.occurred_at >= since).order_by(TelemetryEvent.occurred_at.desc()).limit(15)))
        timeline = [{"at": e.occurred_at.isoformat(), "kind": e.kind, "page": e.page, "summary": _ev_summary(e)} for e in reversed(evs)]
        sub = Subject(path=_target(inc) if inc.kind == "api_unreliable" else None)
        m = re.match(r"^/learn/([^/]+)/([^/]+)", inc.page or "")
        if m:
            sub.course_code, sub.lesson_id = m.group(1), m.group(2)
        if inc.kind == "access_mismatch":
            sub.course_code = _target(inc)
        if sub.lesson_id and not sub.course_code and sub.lesson_id in LESSON_INDEX:
            sub.course_code = LESSON_INDEX[sub.lesson_id][0]
        if inc.kind == "submission_stuck":
            sub.attempt_id = _target(inc) if _is_uuid(_target(inc)) else _latest_id(db, TestAttempt, user.id)
        if inc.kind == "job_stuck":
            sub.job_id = _target(inc) if _is_uuid(_target(inc)) else _latest_id(db, ResumeJob, user.id)
        if inc.kind == "mic_permission":
            sub.error_name = next((e.payload.get("name") for e in evs if e.kind == "mic_error"), None)
        if inc.kind == "ai_unresponsive":
            sub.feature = _target(inc)
        failed: list[str] = []
        for conv in db.scalars(select(Conversation).where(Conversation.student_id == user.id).order_by(Conversation.created_at.desc()).limit(3)):
            iss = db.get(Issue, conv.current_issue_id) if conv.current_issue_id else None
            if iss:
                failed += [a.step_text for a in ledger.attempts(db, iss) if a.outcome == "failed"]
        snap = None
        if user.techsnap_student_ref:
            from app.platform.adapter_view import snapshot_facts  # local import: thin wrapper over SimulatedPlatform
            snap = snapshot_facts(db, user.techsnap_student_ref)
        return IncidentContext(incident_id=str(inc.id), kind=inc.kind, mode=inc.mode, user_id=str(user.id), student_name=user.name,
                               student_ref=user.techsnap_student_ref, page=inc.page, activity=inc.activity, subject=sub, timeline=timeline,
                               occurrences=inc.occurrences, prior_attempts=list(inc.attempts or []), failed_steps=failed[:8], account=snap,
                               consents={"diagnostics": user.diagnostics_consent, "student_response": inc.student_response})


def _target(inc: Incident) -> str:
    return inc.fingerprint.split(":", 1)[1] if ":" in inc.fingerprint else inc.fingerprint


def _is_uuid(s: str) -> bool:
    try:
        uuid.UUID(s)
        return True
    except ValueError:
        return False


def _latest_id(db, model, user_id):
    row = db.scalar(select(model.id).where(model.user_id == user_id).order_by(model.created_at.desc()).limit(1))
    return str(row) if row else None


def _ev_summary(e: TelemetryEvent) -> str:
    p = e.payload or {}
    if e.kind == "api_request":
        return f"{p.get('method', '')} {p.get('path', '')} -> {p.get('status') or ('timeout' if p.get('timeout') else 'network error')}"
    return " ".join(f"{k}={v}" for k, v in list(p.items())[:4])[:140] or e.kind


# ===================================================================================== Knowledge
QUERY = {"playback_failure": "lesson video not playing", "access_mismatch": "payment done but course locked", "submission_stuck": "test submission pending",
         "job_stuck": "resume generation taking long", "mic_permission": "microphone blocked mock interview", "ai_unresponsive": "Snappie AI not responding",
         "api_unreliable": "page keeps loading", "auth_session": "sign in again session expired", "js_exceptions": "page error blank screen"}
ROOT_HINT = {"access_not_synced": "payment succeeded but lessons are locked access sync", "payment_pending": "payment pending",
             "client_network_or_browser": "video not playing network browser", "mic_permission": "microphone blocked", "permission_denied": "microphone blocked allow",
             "device_in_use": "microphone in use by another app", "grading_not_completed": "submission pending never finishes",
             "submit_never_reached_server": "answers saved retake submission", "worker_interrupted": "resume generation taking long retry"}


class KnowledgeAgent(Agent):
    """Approved knowledge only: extractive guidance from the existing RAG index, with citations. No generation."""
    name = "knowledge"

    def run(self, bus: Bus, req: KnowledgeRequest) -> KnowledgeResult:
        q = ROOT_HINT.get(req.root_cause or "", "") + " " + QUERY.get(req.kind, req.kind)
        try:
            hits = retrieve(bus.db, q.strip(), top_k=3)
        except EmbeddingError:
            return KnowledgeResult(grounded=False, guidance=None, citations=[], confidence=0.0)
        if not hits:
            return KnowledgeResult(grounded=False, guidance=None, citations=[], confidence=0.0)
        top = hits[0]
        body = top.text if len(top.text) <= 420 else top.text[:420].rsplit(" ", 1)[0] + "…"
        return KnowledgeResult(grounded=True, guidance=body, confidence=round(top.similarity, 3),
                               citations=[Citation(title=h.doc_title, section=h.heading_path, sample=h.is_sample, score=round(h.similarity, 3)) for h in hits])


# ===================================================================================== Resolution
def _act(tool: str, label: str, reason: str, **inputs) -> ProposedAction:
    perm = tools.TOOLS[tool].permission
    return ProposedAction(id=uuid.uuid4().hex[:10], tool=tool, label=label, permission=perm, requires_approval=perm == "approval_required",
                          reason=reason, inputs={k: str(v) for k, v in inputs.items()})


class ResolutionAgent(Agent):
    """Maps a CONFIRMED/PROBABLE diagnosis to allowlisted tools. Never invents tools; never acts on 'unverified' hypotheses."""
    name = "resolution"

    def run(self, bus: Bus, req) -> ActionPlan | ActionResult:
        if isinstance(req, PlanRequest):
            return self.plan(req)
        raise TypeError("ResolutionAgent.run expects PlanRequest; use execute() for tools")

    def execute(self, bus: Bus, incident: Incident, action: ProposedAction, approved: bool, actor: str) -> ActionResult:
        bus.send("supervisor", self.name, "ExecuteRequest", {"incident": str(incident.id), "action": action.model_dump(), "approved": approved, "actor": actor})
        res = tools.execute(bus.db, incident, action, approved=approved, actor=actor)
        bus.send(self.name, "supervisor", "ActionResult", res)
        return res

    def plan(self, req: PlanRequest) -> ActionPlan:
        ctx, d = req.context, req.diagnosis
        rc, sub = d.root_cause, ctx.subject
        guide = req.knowledge.guidance if req.knowledge and req.knowledge.grounded else None
        if d.conflicts:
            return ActionPlan(escalate=True, reason="Conflicting evidence between checks: " + "; ".join(d.conflicts), guidance=guide)
        already = {a.get("tool") for a in ctx.prior_attempts if a.get("verdict") == "failed"}

        def plan_one(act: ProposedAction, why: str) -> ActionPlan:
            if act.tool in already:
                return ActionPlan(escalate=True, reason=f"{act.tool} was already tried and failed verification; not repeating without a new reason.", guidance=guide)
            return ActionPlan(actions=[act], reason=why, guidance=guide)

        if rc == "access_not_synced" and sub.course_code:
            return plan_one(_act("sync_enrollment_access", "Re-sync your course access", "Payment is confirmed but access was never granted.", course_code=sub.course_code),
                            "Payment confirmed; access sync gap.")
        if rc in ("payment_pending", "payment_failed", "not_enrolled", "access_expired"):
            return ActionPlan(escalate=True, reason=f"{rc.replace('_', ' ')}: payments are read-only for the assistant; a human must review. No charge will be retried.", guidance=guide)
        if rc in ("media_unavailable", "database_unavailable", "backend_error"):
            return ActionPlan(escalate=True, reason=f"{rc.replace('_', ' ')}: infrastructure problem with no authorised recovery operation.", guidance=guide)
        if rc in ("client_network_or_browser", "not_reproducible", "network_path", "session_expired", "transient_timeout"):
            return ActionPlan(guidance=guide or "Reload the page and try again.", reason="Likely local or transient; guided self-help, then verified by the next successful request.")
        if rc in ("worker_interrupted", "job_failed_internal") and sub.job_id:
            return plan_one(_act("retry_resume_job", "Retry your resume generation", "The job stopped progressing.", job_id=sub.job_id), "Safe to re-run own job.")
        if rc == "invalid_input":
            return ActionPlan(guidance="Add your name to the resume form, then generate again.", reason="Input problem on the student's side.")
        if rc == "grading_not_completed" and sub.attempt_id:
            return plan_one(_act("requeue_grading", "Re-run grading of your saved answers", "Answers are saved but grading never finished. Your answers are not changed or resubmitted.", attempt_id=sub.attempt_id),
                            "Answers saved; grading interrupted.")
        if rc == "submit_never_reached_server":
            return ActionPlan(guidance="Your answers were saved automatically. Open the test and press Submit again. The assistant never submits for you.", reason="Student action required.")
        if rc in ("permission_denied", "no_microphone", "device_in_use"):
            return ActionPlan(guidance=guide or "Allow microphone access for this site in your browser settings and reload.", reason="Browser setting on the student's side.")
        if rc == "selected_model_unavailable":
            sel = next((c for c in d.checks if c.name == "model_health"), None)
            alt = C.healthy_alternative(sel.facts["provider"]) if sel else None
            if alt:
                return plan_one(_act("set_model_preference", f"Switch your assistant to {alt}", f"{sel.facts['provider']} is {sel.facts['status']}; {alt} is healthy.", provider_id=alt),
                                "Selected model is down; a healthy one exists.")
            return ActionPlan(escalate=True, reason="No AI model is currently available.", guidance=guide)
        if rc in ("already_completed",):
            return ActionPlan(reason="Already completed on its own; will verify and close.", guidance=None)
        return ActionPlan(escalate=True, reason="No confirmed or probable cause with an authorised recovery; handing to a human.", guidance=guide)


# ===================================================================================== Verification
def _poll(fn, ok, timeout=10.0, step=0.5):
    end = time.time() + timeout
    val = fn()
    while not ok(val) and time.time() < end:
        time.sleep(step)
        val = fn()
    return val


class VerificationAgent(Agent):
    """Independent check. It re-reads state itself and ignores what the tool claimed."""
    name = "verification"

    def run(self, bus: Bus, req: VerifyRequest) -> Verification:
        db, ctx, res = bus.db, req.context, req.result
        user = db.get(User, ctx.user_id)
        db.expire_all()   # never trust a cached read
        checks: list[CheckResult] = []
        reasons: list[str] = []
        if res is not None and res.status != "ok":
            return Verification(verdict="failed", checks=[], reasons=[f"Action did not run ({res.status}): {res.output.get('reason', '')}"])
        tool = res.tool if res else None

        if tool == "sync_enrollment_access":
            a, p = C.access(db, user, ctx.subject.course_code), C.playback(db, user, ctx.subject.lesson_id)
            checks += [a, p]
            if a.status == "pass" and p.status in ("pass", "unknown"):
                b = req.browser
                if b and b.available and b.video is not None:
                    ok = b.video.get("ready_state", 0) >= 1 and not b.video.get("error") and not any(r.get("status") == 403 for r in b.failed_requests)
                    checks.append(CheckResult(name="browser_probe", status="pass" if ok else "fail",
                                              facts={"video_ready_state": b.video.get("ready_state"), "failed_requests": len(b.failed_requests)}))
                    if not ok:
                        return Verification(verdict="inconclusive", checks=checks, reasons=["Server state says access is active but the browser still cannot play: conflicting evidence."])
                    reasons.append("An authorised browser session loaded the lesson and the video is ready")
                else:
                    reasons.append("Browser probe not available; verified from server-side state only")
                return Verification(verdict="verified", checks=checks, reasons=reasons + ["Access is now active and playback is authorised"])
            return Verification(verdict="failed", checks=checks, reasons=["Access/playback authorisation is still failing after the action"])

        if tool == "retry_resume_job":
            jid = ctx.subject.job_id
            c = _poll(lambda: (db.expire_all(), C.resume_job(db, jid))[1], lambda c: c.facts.get("status") in ("done", "failed"), 12)
            checks.append(c)
            j = db.get(ResumeJob, jid) if jid else None
            if j and j.status == "done" and (j.result or {}).get("text"):
                return Verification(verdict="verified", checks=checks, reasons=["Job finished and produced resume text"])
            return Verification(verdict="failed", checks=checks, reasons=[f"Job is '{c.facts.get('status')}' after the retry"])

        if tool == "requeue_grading":
            aid = ctx.subject.attempt_id
            c = _poll(lambda: (db.expire_all(), C.attempt(db, aid))[1], lambda c: c.facts.get("status") == "submitted", 12)
            checks.append(c)
            a = db.get(TestAttempt, uuid.UUID(aid)) if aid else None
            if a and a.status == "submitted":
                expected, _ = jobs.grade(a)    # recompute the score independently from the saved answers
                if a.score == expected:
                    return Verification(verdict="verified", checks=checks, reasons=[f"Attempt graded; score {a.score} matches an independent recomputation from the saved answers"])
                return Verification(verdict="failed", checks=checks, reasons=[f"Score {a.score} does not match recomputed {expected}"])
            return Verification(verdict="failed", checks=checks, reasons=["Attempt is still not graded after re-queueing"])

        if tool == "set_model_preference":
            new = res.output.get("model_after") if res else None
            h = C.model_health(new)
            checks.append(h)
            if h.status == "pass":
                try:
                    r = llm.complete([{"role": "user", "content": "Reply with the single word OK."}], selection=new, max_tokens=12, timeout=45, allow_fallback=False)
                    if r.provider == new and r.text:
                        return Verification(verdict="verified", checks=checks, reasons=[f"A live test completion succeeded on {new} in {r.latency_ms} ms"])
                except llm.LLMError as e:
                    return Verification(verdict="failed", checks=checks, reasons=[f"Health says available but a test completion failed: {str(e)[:100]}"])
            return Verification(verdict="failed", checks=checks, reasons=[f"{new} is not healthy"])

        # ---- no tool: guidance paths verified by state or by a client signal
        if ctx.kind == "submission_stuck":
            c = C.attempt(db, ctx.subject.attempt_id)
            checks.append(c)
            if c.facts.get("status") == "submitted":
                return Verification(verdict="verified", checks=checks, reasons=["Attempt is submitted and graded"])
        if ctx.kind == "job_stuck":
            c = C.resume_job(db, ctx.subject.job_id)
            checks.append(c)
            if c.facts.get("status") == "done":
                return Verification(verdict="verified", checks=checks, reasons=["Job is done"])
        if ctx.kind in ("playback_failure", "access_mismatch") and not tool:
            a = C.access(db, user, ctx.subject.course_code)
            checks.append(a)
        sig = {"mic_permission": "mic_ok", "auth_session": "api_ok", "ai_unresponsive": "ai_ok", "api_unreliable": "api_ok",
               "playback_failure": "video_ok"}.get(ctx.kind)
        if sig and req.client_signal == sig:
            return Verification(verdict="verified", checks=checks, reasons=[f"The browser reported success after the student acted ({sig})"])
        return Verification(verdict="inconclusive", checks=checks, reasons=["Nothing has confirmed the fix yet; waiting for the student's browser to show it works. This is NOT treated as resolved."])


# ===================================================================================== Escalation
NEXT = {"payment_pending": "Check the payment gateway status for this student's payment reference. Do NOT re-charge.",
        "payment_failed": "Confirm with the student whether money was debited; follow the failed-payment refund process.",
        "not_enrolled": "Confirm which course the student expects and whether a payment exists under another email.",
        "access_expired": "Check the subscription end date and offer renewal options.",
        "media_unavailable": "Engineering: the lesson media file is unavailable; check storage/CDN.",
        "backend_error": "Engineering: inspect server errors for the failing endpoint (trace ids in the evidence).",
        "database_unavailable": "Engineering: database connectivity incident; all students are likely affected.",
        "no_saved_answers": "Check whether the student's answers were saved elsewhere before any re-grading; do not grade an empty attempt without their consent.",
        "frontend_defect": "Frontend: reproduce the repeated JavaScript error (message and page are in the evidence).",
        "access_not_synced": "Re-sync enrollment for the course (payment is confirmed) and confirm the student can play the lesson.",
        "worker_interrupted": "Check the background worker health; the student's job may need manual regeneration.",
        "selected_model_unavailable": "No healthy AI model; check provider status/credentials."}


class EscalationAgent(Agent):
    name = "escalation"

    def run(self, bus: Bus, req: HandoverRequest) -> Handover:
        db = bus.db
        inc = db.get(Incident, uuid.UUID(req.incident_id))
        user = db.get(User, inc.user_id)
        findings = []
        for h in inc.hypotheses or []:
            lab = "VERIFIED" if h["status"] == "confirmed" else "INFERRED" if h["status"] == "probable" else "ASSUMED" if h["status"] == "unverified" else None
            if lab:
                findings.append({"label": lab, "text": h["label"] + (f" ({'; '.join(h['because'][:2])})" if h.get("because") else "")})
        for e in (inc.evidence or []):
            if e.get("type") == "check":
                findings.append({"label": "VERIFIED", "text": f"Check {e['name']}: {e['status']} {e.get('facts', {})}"})
            if e.get("type") == "browser":
                findings.append({"label": "VERIFIED", "text": "Browser observation: " + e.get("summary", "")})
        attempts = list(inc.attempts or [])
        rc = (inc.resolution or {}).get("root_cause") or next((h["id"] for h in inc.hypotheses or [] if h["status"] in ("confirmed", "probable")), None)
        suggested = NEXT.get(rc, "Review the evidence below, reproduce the problem and decide on recovery. Do not repeat the failed attempts listed.")
        scope = {"user_specific": "affects this student only", "service_wide": "appears service-wide", "unknown": "scope unknown"}[inc.scope]
        lines = [f"Automatic detection ({inc.mode} mode): {inc.title}. Page: {inc.page or 'unknown'}. Seen {inc.occurrences}x; {scope}.",
                 f"Diagnosis confidence: {inc.confidence}." + (f" Root cause: {rc.replace('_', ' ')}." if rc else " No root cause established.")]
        if attempts:
            lines.append("Already attempted: " + "; ".join(f"{a.get('label') or a.get('tool') or a.get('note')} -> {a.get('verdict') or a.get('status', '')}" for a in attempts) + ".")
        lines.append("Suggested next: " + suggested)
        summary = " ".join(lines)

        conv = db.get(Conversation, inc.conversation_id) if inc.conversation_id else None
        if conv is None:
            conv = Conversation(student_id=user.id, channel="incident", language=user.language_pref or "en", status="open")
            db.add(conv)
            db.flush()
            inc.conversation_id = conv.id
        db.add(Message(conversation_id=conv.id, role="system", content="Automatic handover for human support: " + summary, meta={"incident_id": str(inc.id)}))
        esc, _ = esc_svc.create(db, conv, "incident_service_wide" if inc.scope == "service_wide" else "incident_unresolved", extra=[summary],
                                title=f"[Auto-detected] {inc.title}", category=_category(inc.kind))
        inc.escalation_id, inc.ticket_id = esc.id, esc.ticket_id
        return Handover(reason=req.reason, summary=summary, labelled_findings=findings, attempts=attempts, suggested_next=suggested,
                        escalation_id=str(esc.id), ticket_id=str(esc.ticket_id) if esc.ticket_id else None)


CATEGORY = {"playback_failure": "video_playback", "access_mismatch": "course_access", "submission_stuck": "assessments", "job_stuck": "resume",
            "mic_permission": "mock_interview", "ai_unresponsive": "snappie", "api_unreliable": "technical", "auth_session": "login", "js_exceptions": "technical"}


def _category(kind: str) -> str:
    return CATEGORY.get(kind, "technical")
