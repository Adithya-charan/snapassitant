"""Browser Agent: authorised, consented, time-boxed browser automation with Playwright.

What it IS: a headless browser that opens the student-facing website as that student, with a *read-only* session,
and reports structured evidence (page, DOM summary, video element state, console errors, failed requests,
optional screenshot). It can navigate, reload and click an allowlisted retry control to reproduce a problem.

What it is NOT: unrestricted control of the computer, the student's own browser, or a way to submit forms.
 * session: owned by one student, created only after their consent, expires in a few minutes, read-only (the
   API rejects every non-GET request for a 'diag' token)
 * credentials: the diagnostic token is injected as a cookie by this process; it is never returned, logged
   or shown to an LLM
 * navigation: same-origin allowlisted paths only; clicks: allowlisted test ids only
 * approval-required actions (submit, upload, delete, payment, profile edits) are refused
 * everything is recorded in tool_audit; page text is masked before it is stored
Stagehand (AI-assisted actions) is intentionally not used: see docs/integration-decisions.md."""
from __future__ import annotations

import logging
import re
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from app.agents.bus import Agent, Bus
from app.agents.schemas import BrowserEvidence, BrowserRequest
from app.config import get_settings
from app.core.security import create_diag_refresh_token
from app.db.models import BrowserSession, Incident, ToolAudit, User
from app.monitoring.sanitize import mask

log = logging.getLogger(__name__)
SHOT_DIR = Path(__file__).resolve().parents[2] / "storage" / "diag"
ALLOWED_PATHS = re.compile(r"^/(learn/[\w-]+/[\w-]+|courses(/[\w-]+)?|dashboard|resume|mock-tests(/[\w-]+)?|snappie|mock-interview|compiler)$")
ALLOWED_CLICKS = {"retry-playback", "open-menu", "tab-curriculum"}      # read-only / harmless UI controls
APPROVAL_REQUIRED = ("submit", "upload", "delete", "pay", "save-profile", "enroll")


class BrowserDenied(Exception):
    pass


def available() -> tuple[bool, str | None]:
    try:
        import playwright  # noqa: F401
    except ImportError:
        return False, "Playwright is not installed"
    s = get_settings()
    try:
        httpx.get(s.frontend_base_url, timeout=3)
    except httpx.HTTPError:
        return False, f"The website is not reachable at {s.frontend_base_url}"
    return True, None


def check_action(kind: str, target: str) -> None:
    """Permission check shared by every browser action. Raises BrowserDenied."""
    if kind == "navigate":
        u = urlsplit(target)
        if u.scheme or u.netloc or not ALLOWED_PATHS.match(u.path):
            raise BrowserDenied(f"Navigation to '{target}' is not on the allowlist")
    elif kind == "click":
        if any(w in target.lower() for w in APPROVAL_REQUIRED):
            raise BrowserDenied(f"'{target}' is an approval-required action; the Browser Agent never performs it")
        if target not in ALLOWED_CLICKS:
            raise BrowserDenied(f"Click target '{target}' is not on the allowlist")
    elif kind not in ("reload", "inspect", "screenshot"):
        raise BrowserDenied(f"Unknown browser action '{kind}'")


class BrowserAgent(Agent):
    name = "browser"

    def run(self, bus: Bus, req: BrowserRequest) -> BrowserEvidence:
        ok, why = available()
        if not ok:
            return BrowserEvidence(available=False, reason=why)
        db, s = bus.db, get_settings()
        inc, user = db.get(Incident, uuid.UUID(req.incident_id)), db.get(User, uuid.UUID(req.user_id))
        if inc is None or user is None or inc.user_id != user.id:      # session ownership
            return BrowserEvidence(available=False, reason="Incident does not belong to this student")
        if inc.student_response != "browser":
            return BrowserEvidence(available=False, reason="The student has not consented to browser inspection")
        sess = BrowserSession(user_id=user.id, incident_id=inc.id, expires_at=datetime.now(timezone.utc) + timedelta(minutes=s.browser_session_minutes))
        db.add(sess)
        db.flush()

        def audit(tool: str, status: str, out: dict | None = None, ms: int = 0):
            db.add(ToolAudit(incident_id=inc.id, user_id=user.id, tool=f"browser.{tool}", permission="read_only" if tool != "click" else "low_risk",
                             status=status, actor="agent", input={"session": str(sess.id)}, output=out, duration_ms=ms, mode=inc.mode))
            db.flush()

        path = req.path or (f"/learn/{inc.page.split('/learn/')[1]}" if inc.page and "/learn/" in inc.page else None)
        if req.lesson_id and not path:
            path = f"/learn/{req.lesson_id}"
        if not path:
            sess.status = "closed"
            return BrowserEvidence(available=False, reason="No page to inspect", session_id=str(sess.id))
        try:
            check_action("navigate", path)
        except BrowserDenied as e:
            audit("navigate", "denied", {"reason": str(e)})
            sess.status = "closed"
            return BrowserEvidence(available=False, reason=str(e), session_id=str(sess.id))
        try:
            ev = self._inspect(db, user, inc, sess, path, req.screenshot, audit)
        except Exception as e:  # noqa: BLE001 - browser trouble must never break the investigation
            log.warning("browser inspection failed: %s", e)
            audit("inspect", "error", {"error": type(e).__name__})
            sess.status = "failed"
            return BrowserEvidence(available=False, reason=f"Browser could not run: {type(e).__name__}", session_id=str(sess.id))
        sess.status, sess.closed_at, sess.evidence = "closed", datetime.now(timezone.utc), ev.model_dump(mode="json")
        db.flush()
        return ev

    def _inspect(self, db, user, inc, sess, path, want_shot, audit) -> BrowserEvidence:
        from playwright.sync_api import sync_playwright

        s = get_settings()
        token = create_diag_refresh_token(user.id, user.role, s.browser_session_minutes)
        host = urlsplit(s.frontend_base_url).hostname or "localhost"
        console: list[str] = []
        failed: list[dict] = []
        actions: list[str] = []
        t0 = time.perf_counter()
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel=s.browser_channel or None, headless=s.browser_headless)
            try:
                ctx = browser.new_context(viewport={"width": 1280, "height": 720})
                ctx.add_cookies([{"name": "resolveiq_refresh", "value": token, "domain": host, "path": "/api/v1/auth", "httpOnly": True, "sameSite": "Lax"}])
                page = ctx.new_page()
                page.on("console", lambda m: console.append(mask(m.text, 160)) if m.type == "error" else None)
                page.on("pageerror", lambda e: console.append("pageerror: " + mask(str(e), 160)))
                page.on("requestfailed", lambda r: failed.append({"url": re.sub(r"\?.*", "", r.url)[-80:], "status": 0, "why": mask(r.failure or "", 60)}))
                page.on("response", lambda r: failed.append({"url": re.sub(r"\?.*", "", r.url)[-80:], "status": r.status}) if r.status >= 400 and "/api/" in r.url else None)
                page.goto(s.frontend_base_url + path, wait_until="domcontentloaded", timeout=20000)
                actions.append(f"navigate {path}")
                audit("navigate", "ok", {"path": path}, int((time.perf_counter() - t0) * 1000))
                try:
                    page.wait_for_selector('[data-testid="lesson-player"], [data-testid="lesson-error"]', timeout=15000)
                    page.wait_for_function("() => { const v = document.querySelector('video'); return !v || v.readyState >= 2 || v.error; }", timeout=8000)
                except Exception:  # noqa: BLE001 - stalled video is itself evidence
                    pass
                state = self._read(page)
                if state["video"] and (state["video"].get("error") or state["video"].get("ready_state", 0) < 2) or state["lesson_error"]:
                    try:
                        check_action("click", "retry-playback")
                        if page.locator('[data-testid="retry-playback"]').count():
                            page.locator('[data-testid="retry-playback"]').first.click(timeout=3000)
                            actions.append("click retry-playback")
                            audit("click", "ok", {"target": "retry-playback"})
                            page.wait_for_timeout(2500)
                            state = self._read(page)
                            state["reproduced_after_retry"] = bool(state["lesson_error"] or (state["video"] or {}).get("error"))
                    except BrowserDenied as e:
                        audit("click", "denied", {"reason": str(e)})
                shot_id = None
                if want_shot:
                    SHOT_DIR.mkdir(parents=True, exist_ok=True)
                    f = SHOT_DIR / f"{sess.id}.png"
                    page.screenshot(path=str(f))
                    sess.screenshot_path, shot_id = str(f), str(sess.id)
                    audit("screenshot", "ok", {"file": f.name})
                    actions.append("screenshot (with consent)")
                return BrowserEvidence(available=True, url=re.sub(r"\?.*", "", page.url).replace(s.frontend_base_url, ""), title=mask(page.title(), 80),
                                       headings=state["headings"], buttons=state["buttons"], video=state["video"] | ({"reproduced_after_retry": state.get("reproduced_after_retry")} if state.get("reproduced_after_retry") is not None else {}) if state["video"] else None,
                                       console_errors=console[:8], failed_requests=failed[:8], screenshot_id=shot_id, session_id=str(sess.id), actions=actions,
                                       reason=state["lesson_error"] or None)
            finally:
                browser.close()

    @staticmethod
    def _read(page) -> dict:
        return page.evaluate("""() => {
          const t = el => (el.innerText || '').trim().slice(0, 80);
          const v = document.querySelector('video');
          const err = document.querySelector('[data-testid="lesson-error"]');
          return {
            headings: [...document.querySelectorAll('h1,h2')].slice(0, 6).map(t),
            buttons: [...document.querySelectorAll('button:not([disabled])')].slice(0, 12).map(t).filter(Boolean),
            video: v ? {ready_state: v.readyState, network_state: v.networkState, paused: v.paused, current_time: v.currentTime,
                        duration: isFinite(v.duration) ? v.duration : null, error: v.error ? v.error.code : null} : null,
            lesson_error: err ? t(err) : null
          };
        }""")
