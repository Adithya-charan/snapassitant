"""Real-browser check of the lesson-video troubleshooting fix, as an isolated throw-away student (deleted at the end).

Asks the assistant, from the lesson page, exactly: "Why is every lesson showing the same demo video? Investigate the current lesson and
tell me what is wrong." and verifies the answer is built from verified evidence (not a knowledge-base refusal, not an invention).

Needs: backend on :8000, built frontend served on :5173.   Run: backend/.venv/Scripts/python.exe backend/scripts/e2e_lesson.py"""
import sys
import uuid

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

import httpx  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402
from sqlalchemy import delete, select  # noqa: E402

from app.db.models import ToolAudit, User  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402

BASE, API, SHOTS = "http://localhost:5173", "http://localhost:8000/api/v1", ROOT / "docs" / "screenshots"
PW = "password123"
QUESTION = "Why is every lesson showing the same demo video? Investigate the current lesson and tell me what is wrong."
results: list[tuple[str, bool]] = []
EVIDENCE = ROOT / "docs" / "audit" / "evidence" / "lesson-replies.md"
replies: list[tuple[str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


def assistants(token: str, conv_id: str | None) -> list[dict]:
    if not conv_id:
        return []
    r = httpx.get(f"{API}/conversations/{conv_id}", headers={"Authorization": f"Bearer {token}"}, timeout=30)
    return [m for m in r.json()["messages"] if m["role"] == "assistant"] if r.status_code == 200 else []


def last_assistant(token: str, conv_id: str) -> dict:
    return assistants(token, conv_id)[-1]


def open_panel(page):
    panel = page.get_by_test_id("assistant-panel")
    if panel.is_visible():
        return panel
    try:
        page.get_by_test_id("assistant-launcher").click(timeout=15000)
    except Exception:  # noqa: BLE001  -- keep evidence of WHY the launcher could not be clicked, then click it directly
        info = page.evaluate("""() => { const b = document.querySelector('[data-testid=assistant-launcher]'); const r = b && b.getBoundingClientRect();
          return {rect: r && [r.x, r.y, r.width, r.height].map(Math.round), innerWidth, innerHeight, scrollH: document.scrollingElement.scrollHeight,
                  clientW: document.documentElement.clientWidth, anim: b ? b.getAnimations().length : -1} }""")
        print("  [diag] launcher not stable:", info, flush=True)
        page.screenshot(path=str(SHOTS / "debug-launcher.png"))
        page.get_by_test_id("assistant-launcher").click(force=True)
    panel.wait_for(timeout=10000)
    return panel


def ask(page, token: str, text: str, timeout=120000) -> str:
    """Send a message through the floating assistant; return once the API has stored a NEW assistant reply and the panel is idle."""
    panel = open_panel(page)
    conv_id = page.evaluate("sessionStorage.getItem('resolveiq_conv')")
    n0 = len(assistants(token, conv_id))
    page.get_by_test_id("assistant-input").fill(text)
    page.get_by_test_id("assistant-input").press("Enter")
    import time
    t0 = time.time()
    while time.time() - t0 < timeout / 1000:
        conv_id = page.evaluate("sessionStorage.getItem('resolveiq_conv')")
        if len(assistants(token, conv_id)) > n0:
            break
        time.sleep(0.5)
    else:
        raise TimeoutError("no new assistant reply stored")
    page.wait_for_function("() => !document.querySelector('[data-testid=assistant-panel] [role=status]')", timeout=30000)
    return panel.inner_text()


def main() -> int:
    email = f"e2e-lesson-{uuid.uuid4().hex[:6]}@example.com"
    r = httpx.post(f"{API}/auth/register", json={"email": email, "name": "Lesson Tester", "password": PW}, timeout=30)
    assert r.status_code == 201, r.text
    token, uid = r.json()["access_token"], uuid.UUID(r.json()["user"]["id"])
    H = {"Authorization": f"Bearer {token}"}
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch(channel="msedge", headless=True)
            page = b.new_context(viewport={"width": 1360, "height": 900}).new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)[:160]))
            page.goto(f"{BASE}/login")
            page.fill('input[type="email"]', email); page.fill('input[type="password"]', PW); page.click('button[type="submit"]')
            page.wait_for_url("**/dashboard**", timeout=20000)

            # ---- 1. the preview lesson plays and shows the demo label
            page.goto(f"{BASE}/learn/FULLSTACK-101/FULLSTACK-101-L1")
            page.get_by_test_id("lesson-video").wait_for(timeout=20000)
            page.wait_for_function("() => { const v = document.querySelector('video'); return v && v.readyState >= 2; }", timeout=30000)
            check("lesson 1 (free preview) loads a real video", True)
            check("page shows the honest 'demo video: same clip' label", page.get_by_text("every lesson uses the same sample clip").is_visible())

            # ---- 2. THE QUESTION, from the lesson page
            # start real playback (muted, so the browser allows it) and let it advance, so the page reports a genuinely playing video
            page.evaluate("() => { const v = document.querySelector('video'); v.muted = true; return v.play(); }")
            page.wait_for_function("() => document.querySelector('video').currentTime > 0.4", timeout=20000)
            txt = ask(page, token, QUESTION)
            page.screenshot(path=str(SHOTS / "20-lesson-investigation.png"))
            conv_id = page.evaluate("sessionStorage.getItem('resolveiq_conv')")
            a = last_assistant(token, conv_id)
            c = a["content"]
            replies.append(("1. Preview lesson L1, video playing, student asks the exact question", c))
            check("assistant did NOT refuse (no 'I don't have that information' / no help-article miss)", "I don't have that information" not in c and "help article" not in c.lower())
            check("answer separates 'verified by the server' from 'reported by your browser'", "Verified by the server" in c and "Reported by your browser" in c)
            check("names the current lesson from the page context", "FULLSTACK-101-L1" in c and "Lesson record" in c)
            check("states the measured root cause: one file served for every lesson", "stream the same file" in c and "fingerprint" in c)
            check("includes the live player state the browser reported", "player state **playing**" in c and "Video source: /platform/media/FULLSTACK-101-L1" in c)
            check("says it cannot edit source code and gives developer details (file, function)", "cannot edit source code" in c and "asset_for" in c and "backend/app/platform/media.py" in c)
            check("no signed token or invented URL leaks into the answer", "eyJ" not in c and "t=" not in c and "http" not in c.lower())
            check("reply is evidence, not knowledge-base citations; marked as changing nothing", not a.get("sources") and a["meta"]["investigation"]["changed_anything"] is False)
            check("answer is visible in the assistant panel", "Verified by the server" in txt)
            with SessionLocal() as db:
                rows = list(db.scalars(select(ToolAudit).where(ToolAudit.user_id == uid, ToolAudit.tool == "inspect_lesson_playback")))
            check("read-only tool call audited (permission read_only, status ok)", len(rows) == 1 and rows[0].status == "ok" and rows[0].permission == "read_only", f"rows={len(rows)}")

            # ---- 3. ordinary question on the same page is still answered from the knowledge base (RAG preserved)
            ask(page, token, "How can I reset my password?")
            a2 = last_assistant(token, conv_id)
            check("ordinary question stays grounded: cited knowledge-base sources, no investigation", bool(a2.get("sources")) and "investigation" not in (a2["meta"] or {}))

            # ---- 4. a lesson this student may NOT play (not enrolled): the diagnosis must change with the evidence
            page.goto(f"{BASE}/learn/FULLSTACK-101/FULLSTACK-101-L2")
            page.get_by_test_id("lesson-error").wait_for(timeout=20000)
            check("lesson 2 is honestly blocked for a not-enrolled student (page shows the reason code)", "NOT_ENROLLED" in page.get_by_test_id("lesson-error").inner_text())
            ask(page, token, QUESTION)
            page.screenshot(path=str(SHOTS / "21-lesson-investigation-blocked.png"))
            c3 = last_assistant(token, conv_id)["content"]
            replies.append(("2. Lesson L2, student NOT enrolled (playback refused with 403), same question", c3))
            check("diagnosis follows the evidence: access denied (NOT_ENROLLED), NOT blamed on the demo clip", "NOT_ENROLLED" in c3 and "account/enrolment state problem" in c3 and "nothing is broken on your side" not in c3)
            check("reported player state is 'blocked' with the API status", "player state **blocked**" in c3 and "HTTP 403" in c3)

            # ---- 5. after enrolling, the same question reflects the new state
            e = httpx.post(f"{API}/platform/courses/FULLSTACK-101/enroll", headers=H, timeout=30)
            check("(setup) simulated enrolment of the test student", e.status_code == 201)
            page.goto(f"{BASE}/learn/FULLSTACK-101/FULLSTACK-101-L2")
            page.get_by_test_id("lesson-video").wait_for(timeout=20000)
            ask(page, token, QUESTION)
            c4 = last_assistant(token, conv_id)["content"]
            replies.append(("3. Lesson L2 after the student enrolled, same question", c4))
            check("after enrolment: access allowed (verified) and same-clip finding reported", "allowed to play it" in c4 and "stream the same file" in c4 and "FULLSTACK-101-L2" in c4)

            check("no uncaught page errors", not errors, "; ".join(errors)[:200])
            b.close()
    finally:
        with SessionLocal() as db:
            db.execute(delete(User).where(User.id == uid))
            db.commit()
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    EVIDENCE.write_text("# Assistant replies captured by e2e_lesson.py (real browser, throw-away student)\n\nQuestion asked each time:\n\n> " + QUESTION + "\n\n" +
                        "\n\n".join(f"## {t}\n\n{c}" for t, c in replies) + "\n", encoding="utf-8")
    ok = sum(1 for _, v in results if v)
    print(f"\n{ok}/{len(results)} checks passed", flush=True)
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
