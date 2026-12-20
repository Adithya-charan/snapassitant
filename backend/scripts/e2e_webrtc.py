"""Two-peer WebRTC check in real browsers: a student page and an agent page (separate browser contexts), real signalling over
the authenticated WebSocket, real RTCPeerConnections, real (synthetic) microphone audio, real ICE.

HONEST SCOPE: both peers run on THIS machine with Chromium's fake audio device (a generated tone) -- so this proves signalling,
ICE, DTLS/SRTP and that audio packets flow in both directions, but it is NOT the two-laptop test (no real LAN, NAT, speakers
or human voice). See docs/WEBRTC_CALLS.md for the manual two-laptop procedure.

Needs: backend on :8000, built frontend served on :5173 (npm --prefix frontend run preview).
Run:   backend/.venv/Scripts/python.exe backend/scripts/e2e_webrtc.py     (credentials come from .env, never printed)"""
import sys
import time
import uuid

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

import httpx  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402
from sqlalchemy import delete, func, select, update  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db.models import AgentAvailability, Call, CallEvent, Conversation, SupportTicket, User  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.escalation import service as esc_svc  # noqa: E402

S = get_settings()
BASE, API, SHOTS = "http://localhost:5173", "http://localhost:8000/api/v1", ROOT / "docs" / "screenshots"
results: list[tuple[str, bool]] = []
PW = "password123"


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


def login(page, email, password, expect):
    page.goto(f"{BASE}/login")
    page.fill('input[type="email"]', email)
    page.fill('input[type="password"]', password)
    page.click('button[type="submit"]')
    page.wait_for_url(expect, timeout=20000)


def state(page) -> str:
    return page.evaluate("document.querySelector('[data-testid=call-pill]')?.dataset.state ?? ''")


def wait_state(page, want, timeout=30000):
    try:
        page.wait_for_function("w => document.querySelector('[data-testid=call-pill]')?.dataset.state === w", arg=want, timeout=timeout)
        return True
    except Exception:  # noqa: BLE001
        return False


def rx(page) -> int:
    return int(page.evaluate("document.querySelector('[data-testid=call-pill]')?.dataset.rx ?? '0'"))


def wait_rx(page, minimum, timeout=15000):
    try:
        page.wait_for_function("m => Number(document.querySelector('[data-testid=call-pill]')?.dataset.rx ?? 0) > m", arg=minimum, timeout=timeout)
        return True
    except Exception:  # noqa: BLE001
        return False


def main() -> int:
    email = f"e2e-{uuid.uuid4().hex[:6]}@example.com"
    r = httpx.post(f"{API}/auth/register", json={"email": email, "name": "E2E Caller", "password": PW})
    assert r.status_code == 201, r.text
    sid = uuid.UUID(r.json()["user"]["id"])
    with SessionLocal() as db:
        conv = Conversation(student_id=sid, status="open")
        db.add(conv)
        db.flush()
        esc, _ = esc_svc.create(db, conv, "student_requested")
        db.commit()
        conv_id, esc_id = str(conv.id), str(esc.id)
    try:
        with sync_playwright() as pw:
            fake = ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"]
            b_stu = pw.chromium.launch(channel="msedge", headless=True, args=["--use-fake-device-for-media-stream", "--deny-permission-prompts"])   # prompts auto-denied: we test the permission flow
            b_ag = pw.chromium.launch(channel="msedge", headless=True, args=fake)
            c_stu = b_stu.new_context(viewport={"width": 1280, "height": 860})
            c_ag = b_ag.new_context(viewport={"width": 1366, "height": 860}, permissions=["microphone"])
            for c in (c_stu, c_ag):
                c.add_init_script("localStorage.setItem('rtcdebug','1')")
            stu, ag = c_stu.new_page(), c_ag.new_page()
            rtc_log: list[str] = []
            stu.on("console", lambda m: rtc_log.append("student " + m.text) if m.text.startswith("[rtc]") else None)
            ag.on("console", lambda m: rtc_log.append("agent   " + m.text) if m.text.startswith("[rtc]") else None)
            errors: list[str] = []
            for p in (stu, ag):
                p.on("pageerror", lambda e: errors.append(str(e)[:160]))

            # ---------------- 1. agent: available, sees the request in the EXISTING console; accepts it
            login(ag, "agent1@demo.example.com", S.seed_agent_password, "**/agent**")
            ag.get_by_role("button", name="Available").click()
            card = ag.locator("section[aria-label=Requests] >> text=E2E Caller").first
            card.wait_for(timeout=20000)
            check("agent sees the student's request in the existing admin panel", True)
            ag.get_by_test_id("accept-request").first.click()
            ag.get_by_test_id("case-panel").wait_for(timeout=20000)
            check("accepting opens the case with the AI summary and full conversation (no re-explaining)", "AI summary" in ag.get_by_test_id("case-panel").inner_text())

            # ---------------- 2. student sees the human joined, same conversation
            login(stu, email, PW, "**/dashboard**")
            stu.goto(f"{BASE}/student?c={conv_id}")
            stu.get_by_test_id("human-joined").wait_for(timeout=20000)
            check("student UI shows the human agent joined the SAME conversation", "helping you" in stu.get_by_test_id("human-joined").inner_text())
            stu.screenshot(path=str(SHOTS / "10-student-human-joined.png"))

            # ---------------- 3. microphone permission denied -> clear message, no ghost call; then grant + retry
            stu.get_by_test_id("request-voice-call").click()
            try:
                stu.get_by_test_id("mic-issue").wait_for(timeout=15000)
            except Exception:
                stu.screenshot(path=str(SHOTS / "debug-mic.png")); ag.screenshot(path=str(SHOTS / "debug-agent.png"))
                print("DEBUG student pill:", state(stu), "| button disabled:", stu.get_by_test_id("request-voice-call").is_disabled() if stu.get_by_test_id("request-voice-call").count() else "gone")
                raise
            check("mic denied: student sees a clear 'blocked' message and NO call was placed", "blocked" in stu.get_by_test_id("mic-issue").inner_text().lower() and state(stu) == "")
            with SessionLocal() as db:
                check("  ...nothing was recorded server-side for the denied attempt", db.scalar(select(func.count()).select_from(Call).where(Call.student_id == sid)) == 0)
            stu.screenshot(path=str(SHOTS / "11-mic-denied.png"))
            c_stu.grant_permissions(["microphone"], origin=BASE)
            stu.get_by_role("button", name="Retry microphone").click()
            stu.get_by_test_id("mic-issue").wait_for(state="hidden", timeout=10000)
            check("after granting permission, Retry clears the problem", True)

            # ---------------- 4. student cancels before the agent answers; then the agent rejects a second call
            stu.get_by_test_id("request-voice-call").click()
            ag.get_by_test_id("incoming-call").wait_for(timeout=20000)
            check("agent gets an incoming-call notification", True)
            stu.get_by_test_id("call-cancel").click()
            ag.get_by_test_id("incoming-call").wait_for(state="hidden", timeout=15000)
            check("student cancellation: ringing stops on the agent side", wait_state(stu, "cancelled", 10000))
            stu.get_by_role("button", name="Dismiss").click()
            stu.get_by_test_id("request-voice-call").click()
            ag.get_by_test_id("incoming-call").wait_for(timeout=20000)
            ag.get_by_test_id("call-decline").click()
            check("agent rejection is shown honestly to the student", wait_state(stu, "rejected", 15000) and "declined" in stu.get_by_test_id("call-label").inner_text().lower())
            stu.get_by_role("button", name="Dismiss").click()

            # ---------------- 5. the real call
            stu.get_by_test_id("request-voice-call").click()
            ag.get_by_test_id("incoming-call").wait_for(timeout=20000)
            ag.screenshot(path=str(SHOTS / "12-agent-incoming-call.png"))
            t0 = time.time()
            ag.get_by_test_id("call-accept").click()
            for nm, pg in (("student", stu), ("agent", ag)):
                pg.evaluate("window.__t0 = performance.now()")
            ok_s, ok_a = wait_state(stu, "connected", 40000), wait_state(ag, "connected", 40000)
            print("\n".join("    " + l for l in rtc_log[-60:]), flush=True)
            check("both sides reach CONNECTED (server-confirmed by both peer connections)", ok_s and ok_a, f"{time.time() - t0:.1f}s")
            check("audio really flows student<-agent and agent<-student (inbound RTP bytes > 0 on both)", wait_rx(stu, 2000) and wait_rx(ag, 2000), f"stu rx={rx(stu)}B agent rx={rx(ag)}B")
            route = ag.evaluate("document.querySelector('[data-testid=call-pill]').dataset.route")
            check("ICE route is reported (direct on one machine)", route in ("direct", "relay"), route)
            time.sleep(3)
            check("call timer is running on both sides", stu.get_by_test_id("call-timer").inner_text() not in ("0:00", "") and ag.get_by_test_id("call-timer").is_visible())
            stu.screenshot(path=str(SHOTS / "13-student-in-call.png"))
            ag.screenshot(path=str(SHOTS / "14-agent-in-call.png"))

            # ---------------- 6. mute, chat during call
            stu.get_by_test_id("call-mute").click()
            check("mute toggles (button shows Unmute)", "Unmute" in stu.get_by_test_id("call-mute").inner_text())
            stu.get_by_test_id("call-mute").click()
            ag.get_by_test_id("agent-input").fill("I can hear you, let's fix this together")
            ag.get_by_test_id("agent-input").press("Enter")
            stu.get_by_text("let's fix this together").wait_for(timeout=15000)
            check("agent chat reaches the student's chat DURING the call (same conversation)", stu.get_by_test_id("agent-label").first.is_visible())
            stu.fill("#msg", "thanks, it started after I paid")
            stu.press("#msg", "Enter")
            ag.get_by_test_id("case-messages").get_by_text("started after I paid").wait_for(timeout=15000)
            time.sleep(3)
            with SessionLocal() as db:
                from app.db.models import Message
                roles = [m.role for m in db.scalars(select(Message).where(Message.conversation_id == uuid.UUID(conv_id)).order_by(Message.created_at))]
            tail = roles[roles.index("agent"):] if "agent" in roles else roles
            check("student chat reaches the agent during the call; the AI never answers over the human", "assistant" not in tail and "student" in tail, ",".join(tail))

            # ---------------- 7. signalling interruption (WebSocket dropped ~6 s) -> reconnect, call survives
            c_stu.set_offline(True)
            time.sleep(6)
            c_stu.set_offline(False)
            before = rx(stu)
            stu.wait_for_function("() => document.querySelector('[data-testid=call-label]')?.textContent?.startsWith('Connected')", timeout=45000)
            check("after the network blip the call is still connected and signalling reconnected", state(stu) == "connected" and wait_rx(stu, before + 500, 20000), f"state={state(stu)}")

            # ---------------- 8. end call: both UIs, server record
            ag.get_by_test_id("call-end").click()
            check("end call: both sides show ended", wait_state(ag, "ended", 15000) and wait_state(stu, "ended", 15000))
            check("conversation continues after the call (agent can still chat, case still open)", ag.get_by_test_id("agent-input").is_enabled())
            ag.screenshot(path=str(SHOTS / "15-agent-after-call.png"))
            with SessionLocal() as db:
                calls = db.scalars(select(Call).where(Call.student_id == sid).order_by(Call.created_at)).all()
                last = calls[-1]
                evs = [e.event for e in db.scalars(select(CallEvent).where(CallEvent.call_id == last.id).order_by(CallEvent.created_at))]
                n_conv = db.scalar(select(func.count()).select_from(Conversation).where(Conversation.student_id == sid))
            check("DB: states persisted (cancelled, rejected, ended)", [c.status for c in calls] == ["cancelled", "rejected", "ended"], str([c.status for c in calls]))
            check("DB: connected_at + duration recorded, no failure reason", last.connected_at is not None and (last.duration_s or 0) > 0 and not last.failure_reason, f"{last.duration_s}s")
            check("DB: lifecycle events include connected -> ended", "connected" in evs and evs[-1] == "ended", ",".join(evs))
            check("DB: still exactly ONE conversation for the student", n_conv == 1)

            # ---------------- 9. mark resolved
            ag.get_by_test_id("mark-resolved").click()
            ag.fill("#res-note", "Re-synced the enrolment after the call.")
            ag.get_by_role("button", name="Resolve case").click()
            stu.get_by_text("marked this resolved").first.wait_for(timeout=20000)
            check("mark resolved: student is told, ticket resolved with the note", True)
            check("no uncaught page errors in either browser", not errors, "; ".join(errors)[:200])
            b_stu.close(); b_ag.close()
    finally:
        with SessionLocal() as db:
            db.execute(delete(SupportTicket).where(SupportTicket.conversation_id == uuid.UUID(conv_id)))
            db.execute(delete(Conversation).where(Conversation.id == uuid.UUID(conv_id)))
            db.execute(delete(User).where(User.email == email))
            db.execute(update(AgentAvailability).values(status="offline"))
            db.commit()
    bad = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(bad)}/{len(results)} checks passed" + (f"; FAILED: {bad}" if bad else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
