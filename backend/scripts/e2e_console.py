"""Real-browser check of the human agent console and Developer Mode (frontend :5173, backend :8000, DEVELOPER_MODE=true).
Credentials come from .env and are never printed.  Run: backend/.venv/Scripts/python.exe backend/scripts/e2e_console.py"""
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from playwright.sync_api import sync_playwright  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.devmode import scenarios as sc  # noqa: E402

S = get_settings()
BASE, SHOTS = "http://localhost:5173", ROOT / "docs" / "screenshots"
results: list[tuple[str, bool]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


def login(page, email: str) -> None:
    page.goto(f"{BASE}/login")
    page.fill('input[type="email"]', email)
    page.fill('input[type="password"]', S.seed_agent_password)
    page.click('button[type="submit"]')
    page.wait_for_url("**/agent**", timeout=20000)


def main() -> int:
    with SessionLocal() as db:
        sc.cleanup(db)
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch(channel="msedge", headless=True)
            ctx = b.new_context(viewport={"width": 1366, "height": 860})
            page = ctx.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)[:150]))

            # ---- admin: Developer Mode
            login(page, "admin@demo.example.com")
            check("admin lands on the agent console", "/agent" in page.url)
            page.goto(f"{BASE}/agent/dev")
            page.wait_for_selector('[data-testid="scenario-video_access_denied"]', timeout=20000)
            n = page.locator('[data-testid^="scenario-"]').count()
            check("Developer Mode lists the scenarios, labelled SIMULATED", n >= 10 and page.get_by_text("SIMULATED").count() >= 1, f"{n} scenarios")
            check("the normal-activity control is marked 'must raise nothing'", "must raise nothing" in page.locator('[data-testid="scenario-normal_activity"]').inner_text())

            card = page.locator('[data-testid="scenario-video_access_denied"]')
            card.get_by_role("button", name="Run").click()
            card.get_by_text("PASSED").or_(card.get_by_text("FAILED")).first.wait_for(timeout=150000)
            txt = card.inner_text()
            check("access-denied scenario ran the real pipeline and PASSED", "PASSED" in txt, txt.split("Actual")[-1][:140].replace("\n", " "))
            check("scenario reports the root cause and a verified final state", "access" in txt.lower() and "verified" in txt.lower())
            page.screenshot(path=str(SHOTS / "08-developer-mode.png"), full_page=False)

            ctl = page.locator('[data-testid="scenario-normal_activity"]')
            ctl.get_by_role("button", name="Run").click()
            ctl.get_by_text("PASSED").or_(ctl.get_by_text("FAILED")).first.wait_for(timeout=90000)
            check("negative control raised no incident and PASSED", "PASSED" in ctl.inner_text() and "nothing" in ctl.inner_text().lower())

            card.get_by_role("link", name="Open incident").click()
            page.wait_for_selector('[data-testid="incident-detail"]', timeout=20000)
            d = page.locator('[data-testid="incident-detail"]').inner_text().lower()
            check("incident detail shows hypotheses, evidence and the audit trail", all(w in d for w in ("evidence", "audit")) and "confirmed" in d)
            check("developer incidents are labelled simulated", "simulated" in page.locator("body").inner_text().lower())
            page.screenshot(path=str(SHOTS / "09-incident-detail.png"), full_page=True)

            page.goto(f"{BASE}/agent/incidents")
            page.wait_for_selector("text=Incidents", timeout=15000)
            check("incident list page renders for staff", page.locator("body").inner_text().count("Incident") >= 1)
            b.close()

            # ---- ordinary agent: sees incidents, but Developer Mode is admin-only
            b2 = pw.chromium.launch(channel="msedge", headless=True)
            p2 = b2.new_context(viewport={"width": 1366, "height": 860}).new_page()
            p2.on("pageerror", lambda e: errors.append(str(e)[:150]))
            login(p2, "agent1@demo.example.com")
            p2.goto(f"{BASE}/agent/dev")
            p2.wait_for_selector("text=admin-only", timeout=15000)     # appears once /dev/status has answered
            body = p2.locator("body").inner_text()
            check("a non-admin agent cannot run scenarios", "admin-only" in body.lower() and p2.locator('[data-testid^="scenario-"]').count() == 0)
            p2.goto(f"{BASE}/agent/incidents")
            p2.wait_for_selector("text=Incidents", timeout=15000)
            check("a non-admin agent can open the incident list", True)
            b2.close()
            check("no uncaught JavaScript errors", not errors, "; ".join(errors[:2]))
    finally:
        with SessionLocal() as db:
            n = sc.cleanup(db)
        print(f"cleaned up {n} fixture user(s)")
    ok = sum(1 for _, o in results if o)
    print(f"\n{ok}/{len(results)} checks passed")
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
