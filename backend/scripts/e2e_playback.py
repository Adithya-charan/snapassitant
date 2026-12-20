"""End-to-end check in a REAL browser against the running app (frontend :5173, backend :8000).

Scenario (production mode, no simulated events): seeded student1 has a successful payment but access was never granted, so the
lesson API genuinely answers 403. The script then plays the student: browse -> consent -> hit the failure -> accept ResolveIQ's
offer -> approve the fix -> watch the video play. It restores the seeded state afterwards.

Run:  backend/.venv/Scripts/python.exe backend/scripts/e2e_playback.py
Credentials are read from the project's .env; nothing is printed or stored."""
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from playwright.sync_api import sync_playwright  # noqa: E402
from sqlalchemy import delete, select, update  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db.models import (AgentRun, BrowserSession, Incident, SimEnrollment, TelemetryEvent, ToolAudit, User)  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402

S = get_settings()
BASE = "http://localhost:5173"
SHOTS = ROOT / "docs" / "screenshots"
EMAIL = "student1@demo.example.com"
results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


def reset_state() -> None:
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.email == EMAIL))
        ids = [i.id for i in db.scalars(select(Incident).where(Incident.user_id == u.id))]
        if ids:
            db.execute(delete(ToolAudit).where(ToolAudit.incident_id.in_(ids)))
            db.execute(delete(AgentRun).where(AgentRun.incident_id.in_(ids)))
            db.execute(delete(BrowserSession).where(BrowserSession.incident_id.in_(ids)))
        db.execute(delete(TelemetryEvent).where(TelemetryEvent.user_id == u.id))
        db.execute(delete(Incident).where(Incident.user_id == u.id))
        db.execute(update(SimEnrollment).where(SimEnrollment.student_ref == u.techsnap_student_ref, SimEnrollment.course_code == "FULLSTACK-101").values(access_status="not_granted"))
        u.diagnostics_consent = False
        db.commit()


def db_incidents() -> list[Incident]:
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.email == EMAIL))
        return list(db.scalars(select(Incident).where(Incident.user_id == u.id, Incident.mode == "production")))


def main() -> int:
    reset_state()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel=S.browser_channel or None, headless=True)
            page = browser.new_context(viewport={"width": 1280, "height": 860}).new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)[:120]))

            # ---- sign in through the real login form
            page.goto(f"{BASE}/login")
            page.fill('input[type="email"]', EMAIL)
            page.fill('input[type="password"]', S.seed_student_password)
            page.click('button[type="submit"]')
            page.wait_for_url("**/dashboard", timeout=15000)
            check("login redirects a student to /dashboard", True)
            page.wait_for_selector('[data-testid="consent-toggle"]', timeout=15000)
            page.screenshot(path=str(SHOTS / "01-dashboard.png"))

            # ---- consent to monitoring (off by default)
            check("monitoring is OFF by default", not page.locator('[data-testid="consent-toggle"]').is_checked())
            page.click('[data-testid="consent-toggle"]')
            page.wait_for_function("() => document.querySelector('[data-testid=consent-toggle]').checked")
            time.sleep(1)
            with SessionLocal() as db:
                check("consent is stored server-side", bool(db.scalar(select(User.diagnostics_consent).where(User.email == EMAIL))))

            # ---- normal browsing must not raise anything
            for path in ("/courses", "/jobs", "/events", "/roadmaps", "/community"):
                page.goto(BASE + path); page.wait_for_load_state("networkidle"); time.sleep(0.4)
            page.goto(BASE + "/courses"); page.screenshot(path=str(SHOTS / "02-courses.png"))
            time.sleep(4)
            check("normal browsing raises no incident (negative control)", len(db_incidents()) == 0, f"{len(db_incidents())} incidents")

            # ---- the natural failure: lesson denied (payment OK, access never granted)
            page.goto(f"{BASE}/courses/FULLSTACK-101")
            page.wait_for_selector('[data-testid="access-warning"]', timeout=15000)
            check("course page tells the student their access is not active", True)
            page.click('a[href="/learn/FULLSTACK-101/FULLSTACK-101-L2"]')
            page.wait_for_selector('[data-testid="lesson-error"]', timeout=15000)
            check("lesson shows an honest error (real HTTP 403)", "ACCESS_NOT_GRANTED" in page.inner_text('[data-testid="lesson-error"]'))
            page.screenshot(path=str(SHOTS / "03-lesson-denied.png"))

            # ---- ResolveIQ notices on its own
            page.wait_for_selector('[data-testid="assistant-nudge"]', timeout=30000)
            check("ResolveIQ nudges the student without being asked", True)
            page.click('[data-testid="assistant-launcher"]')
            page.wait_for_selector('[data-testid="incident-card"][data-status="detected"]', timeout=15000)
            ctx = page.inner_text('[data-testid="assistant-context"]')
            check("assistant knows which page the student is on", "Lesson" in ctx, ctx)
            page.screenshot(path=str(SHOTS / "04-incident-detected.png"))
            incs = db_incidents()
            check("exactly one production incident, grouped (not one per retry)", len(incs) == 1 and incs[0].kind == "playback_failure", f"{[i.kind for i in incs]}")

            # ---- consent to a browser inspection, the Browser Agent opens the page
            page.click('[data-testid="incident-browser"]')
            t0 = time.time()
            page.wait_for_selector('[data-testid="incident-card"][data-status="awaiting_approval"]', timeout=180000)
            check("investigation reaches 'awaiting approval' with a cause", True, f"{time.time() - t0:.0f}s")
            msg = page.inner_text('[data-testid="incident-message"]')
            check("student is told the cause in plain language", "access" in msg.lower(), msg[:90])
            page.screenshot(path=str(SHOTS / "05-awaiting-approval.png"))
            with SessionLocal() as db:
                inc = db.scalar(select(Incident).where(Incident.mode == "production", Incident.kind == "playback_failure", Incident.user_id == db.scalar(select(User.id).where(User.email == EMAIL))))
                ev_types = [e.get("type") for e in inc.evidence or []]
                br = next((e for e in inc.evidence if e.get("type") == "browser"), None)
                check("Browser Agent evidence recorded", br is not None and br.get("available") is True, (br or {}).get("summary", "")[:110])
                check("browser evidence includes a screenshot (consented)", bool(br and br.get("screenshot_id")))
                check("diagnosis confirmed from deterministic checks", inc.confidence == "confirmed", inc.confidence or "")

            # ---- approve the fix; verification is independent
            page.click('[data-testid="incident-approve"]')
            page.wait_for_selector('[data-testid="incident-card"][data-status="verified_resolved"]', timeout=180000)
            check("fix applied and independently verified", True)
            page.screenshot(path=str(SHOTS / "06-verified.png"))
            with SessionLocal() as db:
                acc = db.scalar(select(SimEnrollment.access_status).where(SimEnrollment.student_ref == "TS-1001", SimEnrollment.course_code == "FULLSTACK-101"))
                check("platform state really changed (access now active)", acc == "active", str(acc))
                audit = [(a.tool, a.status, a.permission) for a in db.scalars(select(ToolAudit).where(ToolAudit.mode == "production"))]
                check("every action is in the audit log", any(t == "sync_enrollment_access" and st == "ok" for t, st, _ in audit) and any(t.startswith("browser.") for t, _, _ in audit), str(len(audit)))

            # ---- the student can now actually watch the video
            auto = True
            try:
                page.wait_for_selector('[data-testid="lesson-player"]', timeout=15000)   # the blocked lesson re-checks itself once the fix is verified
            except Exception:  # noqa: BLE001
                auto = False
            check("blocked lesson re-checks itself after the verified fix (no manual refresh)", auto)
            page.click('[data-testid="assistant-launcher"]')       # close panel
            if not auto:
                page.click('[data-testid="retry-playback"]')
                page.wait_for_selector('[data-testid="lesson-player"]', timeout=15000)
            page.wait_for_function("() => { const v = document.querySelector('video'); return v && v.readyState >= 2; }", timeout=20000)
            page.evaluate("() => { const v = document.querySelector('video'); v.muted = true; return v.play(); }")
            time.sleep(2.5)
            t = page.evaluate("() => { const v = document.querySelector('video'); return v ? v.currentTime : -1; }")
            check("video really plays after the fix", t > 0.5, f"currentTime={t:.1f}s")
            page.screenshot(path=str(SHOTS / "07-video-playing.png"))
            check("no uncaught JavaScript errors during the run", not errors, "; ".join(errors[:2]))
            browser.close()
    finally:
        reset_state()
        print("restored seeded state (access not_granted, consent off, test incidents removed)")
    bad = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(bad)}/{len(results)} checks passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
