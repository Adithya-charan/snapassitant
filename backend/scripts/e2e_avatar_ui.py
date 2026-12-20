"""What does the STUDENT actually see when they press 'Show avatar (beta)' today? Real browser, real Beyond Presence session, throw-away student.
Costs ~25 s of Beyond Presence session time.   Run: backend/.venv/Scripts/python.exe backend/scripts/e2e_avatar_ui.py"""
import sys
import time
import uuid
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

import httpx  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402
from sqlalchemy import delete  # noqa: E402

from app.db.models import User  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402

BASE, API, SHOTS = "http://localhost:5173", "http://localhost:8000/api/v1", ROOT / "docs" / "screenshots"
PW = "password123"

email = f"avatar-ui-{uuid.uuid4().hex[:6]}@example.com"
r = httpx.post(f"{API}/auth/register", json={"email": email, "name": "Avatar UI", "password": PW}, timeout=30)
uid = uuid.UUID(r.json()["user"]["id"])
try:
    with sync_playwright() as pw:
        b = pw.chromium.launch(channel="msedge", headless=True)
        page = b.new_context(viewport={"width": 1360, "height": 900}).new_page()
        page.goto(f"{BASE}/login"); page.fill('input[type="email"]', email); page.fill('input[type="password"]', PW); page.click('button[type="submit"]')
        page.wait_for_url("**/dashboard**", timeout=20000)
        page.goto(f"{BASE}/student")
        page.get_by_role("button", name="AI voice").click()
        card = page.get_by_label("AI voice assistant")
        card.wait_for(timeout=20000)
        t0 = time.time()
        card.get_by_role("button", name="Show avatar (beta)").click()
        try:
            card.get_by_text("Avatar preview").wait_for(timeout=45000)
            print(f"UI claims the avatar is connected after {time.time() - t0:.1f}s ('Avatar preview — it is connected …' text shown)")
        except Exception as e:  # noqa: BLE001
            print("UI never reached the 'connected' state:", str(e)[:120])
        time.sleep(12)
        info = page.evaluate("""() => { const c = document.querySelector('[aria-label="AI voice assistant"]'); const v = c && c.querySelector('video');
            return {video_elements: c ? c.querySelectorAll('video').length : -1, audio_elements: c ? c.querySelectorAll('audio').length : -1,
                    video: v ? {w: v.videoWidth, h: v.videoHeight, paused: v.paused, readyState: v.readyState, frames: (v.getVideoPlaybackQuality && v.getVideoPlaybackQuality().totalVideoFrames)} : null,
                    text: c ? c.innerText.slice(0, 300) : null} }""")
        print("what the student sees after 12 s:", info)
        page.screenshot(path=str(SHOTS / "22-avatar-current-behaviour.png"))
        b.close()
finally:
    with SessionLocal() as db:
        db.execute(delete(User).where(User.id == uid)); db.commit()
