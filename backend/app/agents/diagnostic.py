"""Diagnostic Agent: facts from deterministic checks, hypotheses from explicit rules.
An LLM may *suggest* extra hypotheses when rules find nothing, but they are labelled 'unverified' and are never
used to choose an action."""
from __future__ import annotations

import logging

from pydantic import BaseModel, Field

from app.agents import checks as C
from app.agents.bus import Agent, Bus
from app.agents.schemas import CheckResult, DiagnoseRequest, Diagnosis, Hypothesis
from app.config import get_settings
from app.db.models import Incident, User
from app.llm import router as llm

log = logging.getLogger(__name__)

ACCESS_CAUSES = {
    "ACCESS_NOT_GRANTED": ("access_not_synced", "Payment succeeded but course access was never granted (sync gap)"),
    "PAYMENT_PENDING": ("payment_pending", "Payment is still pending confirmation"),
    "PAYMENT_FAILED": ("payment_failed", "Payment failed"),
    "NOT_ENROLLED": ("not_enrolled", "Student is not enrolled in this course"),
    "ACCESS_EXPIRED": ("access_expired", "Course access has expired"),
}


def H(id: str, label: str, status: str, *because: str, source: str = "rules") -> Hypothesis:
    return Hypothesis(id=id, label=label, status=status, because=list(because), source=source)


class _LLMHyps(BaseModel):
    hypotheses: list[dict] = Field(default_factory=list, max_length=2)


def _finish(hyps: list[Hypothesis], checks: list[CheckResult], scope: str, conflicts: list[str] | None = None) -> Diagnosis:
    top = next((h for h in hyps if h.status == "confirmed"), None) or next((h for h in hyps if h.status == "probable"), None)
    conf = "confirmed" if any(h.status == "confirmed" for h in hyps) else "probable" if top else "unresolved"
    return Diagnosis(hypotheses=hyps, checks=checks, confidence=conf, scope=scope, root_cause=top.id if top else None, conflicts=conflicts or [])


def _scope(checks: list[CheckResult]) -> str:
    by = {c.name: c for c in checks}
    if by.get("database") and by["database"].status == "fail":
        return "service_wide"
    if by.get("media_file") and by["media_file"].status == "fail":
        return "service_wide"
    be = by.get("backend_errors")
    if be and be.status == "fail" and be.facts.get("distinct_users", 0) >= 2:
        return "service_wide"
    if by.get("model_health") and by["model_health"].status == "fail" and by["model_health"].facts.get("provider") == llm.default_id("main"):
        return "service_wide"
    return "user_specific"


class DiagnosticAgent(Agent):
    name = "diagnostic"

    def run(self, bus: Bus, req: DiagnoseRequest) -> Diagnosis:
        db, ctx = bus.db, req.context
        user = db.get(User, ctx.user_id)
        inc = db.get(Incident, ctx.incident_id)
        fn = {"playback_failure": self._playback, "access_mismatch": self._playback, "api_unreliable": self._api,
              "auth_session": self._auth, "submission_stuck": self._submission, "job_stuck": self._job, "mic_permission": self._mic,
              "ai_unresponsive": self._ai, "js_exceptions": self._js}.get(ctx.kind)
        d = fn(db, user, inc, req) if fn else _finish([], [], "unknown")
        if d.confidence == "unresolved" and ctx.mode == "production" and get_settings().default_model_id != "none":
            d = self._llm_suggestions(d, ctx)
        return d

    # ---- per-kind rules ------------------------------------------------------------------
    def _playback(self, db, user, inc, req):
        ctx, b = req.context, req.browser
        checks = [C.access(db, user, ctx.subject.course_code), C.playback(db, user, ctx.subject.lesson_id), C.media_file(),
                  C.backend_errors(db, "/platform/lessons/:id/playback", list(inc.trace_ids or []))]
        acc, media_c = checks[0], checks[2]
        hyps: list[Hypothesis] = []
        conflicts: list[str] = []
        code = acc.facts.get("code")
        if acc.status == "fail" and code in ACCESS_CAUSES:
            hid, label = ACCESS_CAUSES[code]
            hyps.append(H(hid, label, "confirmed", f"course_access check: {code}", f"payment={acc.facts.get('payment_status')}, access={acc.facts.get('access_status')} (simulated platform data)"))
            for other, (oid, olabel) in ACCESS_CAUSES.items():
                if other != code:
                    hyps.append(H(oid, olabel, "rejected", f"Access state is {code}"))
        elif acc.status == "pass":
            hyps.append(H("access_not_synced", ACCESS_CAUSES["ACCESS_NOT_GRANTED"][1], "rejected", "Course access is active"))
            if media_c.status == "fail":
                hyps.append(H("media_unavailable", "The lesson media file is unavailable on the server", "confirmed", "media_file check failed"))
            elif b and b.available and b.video and b.video.get("ready_state", 0) >= 2 and not b.video.get("error"):
                hyps.append(H("not_reproducible", "Playback works now; the earlier failure was transient or local to the student's browser/network",
                              "probable", "Authorised browser session loaded the lesson and the video is ready"))
            else:
                hyps.append(H("client_network_or_browser", "Access and media are fine on the server, so a network stall or browser problem on the student's side is most likely",
                              "probable", "Access active, media present, no server error seen"))
            if b and b.available and b.failed_requests and any(r.get("status") == 403 for r in b.failed_requests):
                conflicts.append("Server-side check says access is active but the browser session still received a 403 on playback")
        else:
            hyps.append(H("unknown_course", "Could not tell which course/lesson was involved", "unverified", "No course/lesson in the evidence"))
        return _finish(hyps, checks, _scope(checks), conflicts)

    def _api(self, db, user, inc, req):
        ctx = req.context
        path = ctx.subject.path
        checks = [C.database(db), C.backend_errors(db, path, list(inc.trace_ids or []))]
        be = checks[1]
        hyps: list[Hypothesis] = []
        if checks[0].status == "fail":
            hyps.append(H("database_unavailable", "The database is unreachable", "confirmed", "database check failed"))
        elif be.status == "fail":
            hyps.append(H("backend_error", f"The server returned errors for {path}", "confirmed",
                          f"{be.facts['backend_5xx_events']} backend 5xx events, {be.facts['server_error_spans']} error spans"))
        elif be.facts["traces_checked"] and not be.facts["server_saw_request"]:
            hyps.append(H("network_path", "The requests never reached the server (connection or network problem on the student's side)", "probable",
                          "Client trace ids have no matching server span"))
        else:
            hyps.append(H("intermittent_unknown", "Failures reported by the browser, but the server shows no errors", "unverified", "No server-side evidence"))
        return _finish(hyps, checks, _scope(checks))

    def _auth(self, db, user, inc, req):
        checks = [CheckResult(name="account_active", status="pass" if user.is_active else "fail", facts={"is_active": user.is_active})]
        h = [H("session_expired", "The sign-in session expired or the browser blocks the refresh cookie", "probable", "Refresh requests rejected repeatedly (reported by the browser)")] if user.is_active else \
            [H("account_disabled", "The account is disabled", "confirmed", "account_active check failed")]
        return _finish(h, checks, "user_specific")

    def _submission(self, db, user, inc, req):
        a = C.attempt(db, req.context.subject.attempt_id)
        hyps: list[Hypothesis] = []
        st = a.facts.get("status")
        if a.status == "unknown":
            hyps.append(H("attempt_not_found", "No server-side attempt matches the report", "unverified", "attempt_state: not found"))
        elif st == "submitted":
            hyps.append(H("already_completed", "The submission has completed in the meantime", "confirmed", "attempt_state: submitted"))
        elif st == "submitting" and a.facts.get("answers_saved", 0) > 0:
            hyps.append(H("grading_not_completed", "Answers are saved on the server but grading never completed", "confirmed",
                          f"attempt_state: submitting for {a.facts.get('pending_seconds')}s, {a.facts['answers_saved']} answers saved"))
        elif st == "submitting":
            hyps.append(H("no_saved_answers", "Submission is pending and no answers were saved server-side", "probable", "attempt_state: 0 answers saved"))
        elif st == "in_progress":
            hyps.append(H("submit_never_reached_server", "The submit request never reached the server; the attempt is still open", "confirmed",
                          f"attempt_state: in_progress with {a.facts.get('answers_saved')} saved answers"))
        return _finish(hyps, [a], "user_specific")

    def _job(self, db, user, inc, req):
        j = C.resume_job(db, req.context.subject.job_id)
        st = j.facts.get("status")
        hyps: list[Hypothesis] = []
        if j.status == "unknown":
            hyps.append(H("job_not_found", "No job matches", "unverified", "resume_job: not found"))
        elif st == "done":
            hyps.append(H("already_completed", "The job completed in the meantime", "confirmed", "resume_job: done"))
        elif st == "failed" and not j.facts.get("payload_has_name"):
            hyps.append(H("invalid_input", "Generation failed because the resume has no name", "confirmed", f"resume_job error: {j.facts.get('error')}"))
        elif st == "failed":
            hyps.append(H("job_failed_internal", "The generation job failed", "probable", f"resume_job error: {j.facts.get('error')}"))
        else:
            hyps.append(H("worker_interrupted", "The job stopped progressing (worker was interrupted)", "probable",
                          f"resume_job: {st} for {j.facts.get('age_seconds')}s (state is verified; the cause is inferred)"))
        return _finish(hyps, [j], "user_specific")

    def _mic(self, db, user, inc, req):
        n = req.context.subject.error_name or "unknown"
        label = {"NotAllowedError": ("permission_denied", "The browser's microphone permission for this site is blocked"),
                 "NotFoundError": ("no_microphone", "No microphone device was found"),
                 "NotReadableError": ("device_in_use", "The microphone is in use by another application")}.get(n)
        hyps = [H(label[0], label[1], "probable", f"Browser reported {n} (client-side; the server cannot verify it)")] if label else \
               [H("mic_unknown", "Microphone could not be opened", "unverified", f"Browser reported {n}")]
        return _finish(hyps, [], "user_specific")

    def _ai(self, db, user, inc, req):
        sel = user.model_pref
        mh = C.model_health(sel)
        hyps: list[Hypothesis] = []
        if mh.status == "fail":
            alt = C.healthy_alternative(mh.facts["provider"])
            hyps.append(H("selected_model_unavailable", f"The model in use ({mh.facts['provider']}) is not available: {mh.facts['status']}", "confirmed",
                          f"model_health: {mh.facts['detail']}", f"healthy alternative: {alt or 'none'}"))
        else:
            hyps.append(H("transient_timeout", "The model is healthy now; the timeout was transient or the request was too slow", "probable", "model_health: available"))
        return _finish(hyps, [mh], _scope([mh]))

    def _js(self, db, user, inc, req):
        return _finish([H("frontend_defect", "A repeated JavaScript error suggests a defect in the page", "probable",
                          "Same error raised repeatedly (reported by the browser)")], [], "unknown")

    def _llm_suggestions(self, d: Diagnosis, ctx) -> Diagnosis:
        try:
            r = llm.complete([{"role": "system", "content": "List up to 2 possible causes of the support problem as JSON: {\"hypotheses\":[{\"label\":str}]}. Short, no advice."},
                              {"role": "user", "content": f"Problem kind: {ctx.kind}. Page: {ctx.page}. Timeline: {[e.get('summary') for e in ctx.timeline][:5]}"}],
                             schema=_LLMHyps, timeout=20, max_tokens=200)
            for i, h in enumerate(r.parsed.hypotheses[:2]):
                d.hypotheses.append(H(f"llm_{i}", str(h.get("label", ""))[:160], "unverified", "Suggested by a language model; NOT verified and never used to choose an action", source="llm"))
        except llm.LLMError:
            pass
        return d
