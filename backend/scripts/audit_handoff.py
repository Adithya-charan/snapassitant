"""Admin hand-off audit against the LIVE backend: throw-away students + the seeded agents/admin (passwords read from .env inside the process, never printed).
Covers: duplicate requests (incl. simultaneous double-click), two agents accepting at once, ownership, unauthorized access, 'student must not re-explain',
reject / cancel / assign / resolve. Run: backend/.venv/Scripts/python.exe backend/scripts/audit_handoff.py"""
import sys
import threading
import time
import uuid
from pathlib import Path

import httpx

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import delete, func, select  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db.models import Escalation, SupportTicket, User  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402

API = "http://localhost:8000/api/v1"
S = get_settings()
checks: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    checks.append((name, ok, detail))
    print(f"   {'PASS' if ok else 'FAIL'}  {name}  [{detail}]", flush=True)


def hdr(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def login(email: str) -> dict:
    r = httpx.post(f"{API}/auth/login", json={"email": email, "password": S.seed_agent_password}, timeout=60)
    r.raise_for_status()
    return hdr(r.json()["access_token"])


def student(tag: str) -> tuple[dict, uuid.UUID]:
    r = httpx.post(f"{API}/auth/register", json={"email": f"ho-{tag}-{uuid.uuid4().hex[:5]}@example.com", "name": f"Handoff {tag}", "password": "password123"}, timeout=60)
    r.raise_for_status()
    return hdr(r.json()["access_token"]), uuid.UUID(r.json()["user"]["id"])


def parallel(calls: list):
    """Run callables at the same instant; returns their results."""
    gate, out = threading.Barrier(len(calls)), [None] * len(calls)

    def run(i, fn):
        gate.wait()
        out[i] = fn()
    ts = [threading.Thread(target=run, args=(i, fn)) for i, fn in enumerate(calls)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    return out


def main() -> int:
    a1, a2, adm = login("agent1@demo.example.com"), login("agent2@demo.example.com"), login("admin@demo.example.com")
    agents = {x["name"]: x["id"] for x in httpx.get(f"{API}/agent/agents", headers=adm, timeout=60).json()}
    have_two = len(agents) >= 2         # the two seeded agents (the admin may also have an agent record; it is excluded below)
    uids: list[uuid.UUID] = []
    try:
        sA, uA = student("A"); sB, uB = student("B"); uids += [uA, uB]
        cl = httpx.Client(timeout=120)
        cid = cl.post(f"{API}/conversations", headers=sA).json()["id"]
        j = cl.post(f"{API}/conversations/{cid}/messages", headers=sA, json={"content": "I purchased a course but I cannot access it"}).json()
        j = cl.post(f"{API}/conversations/{cid}/messages", headers=sA, json={"content": "I already tried that, it still doesn't work"}).json()
        print(f"setup: student asked twice; AI decision on 2nd turn = {j['decision']}", flush=True)

        print("\n=== 1. duplicate requests (including a simultaneous double/triple click) ===")
        res = parallel([lambda: httpx.post(f"{API}/escalations", headers=sA, json={"conversation_id": cid}, timeout=60) for _ in range(4)])
        ids = {r.json().get("id") for r in res if r.status_code in (200, 201)}
        with SessionLocal() as db:
            n = db.scalar(select(func.count()).select_from(Escalation).where(Escalation.conversation_id == uuid.UUID(cid), Escalation.status.in_(["pending", "accepted"])))
            tix = db.scalar(select(func.count()).select_from(SupportTicket).where(SupportTicket.conversation_id == uuid.UUID(cid)))
        check("4 simultaneous 'talk to a human' requests create ONE open escalation", len(ids) == 1 and n == 1, f"distinct ids returned={len(ids)}, open rows in DB={n}, tickets={tix}")
        eid = next(iter(ids))
        again = httpx.post(f"{API}/escalations", headers=sA, json={"conversation_id": cid}, timeout=60)
        check("a later repeat request reuses the same escalation", again.json().get("id") == eid, f"HTTP {again.status_code}")

        print("\n=== 2. unauthorized access while it is pending ===")
        check("anonymous cannot accept", httpx.post(f"{API}/agent/escalations/{eid}/accept", timeout=60).status_code == 401, "")
        check("a student cannot accept", httpx.post(f"{API}/agent/escalations/{eid}/accept", headers=sB, timeout=60).status_code == 403, "")
        check("a student cannot see the agent queue", httpx.get(f"{API}/agent/queue", headers=sB, timeout=60).status_code == 403, "")
        check("another student cannot read the escalation", httpx.get(f"{API}/escalations/{eid}", headers=sB, timeout=60).status_code == 404, "")
        check("another student cannot cancel it", httpx.post(f"{API}/escalations/{eid}/cancel", headers=sB, timeout=60).status_code == 404, "")

        print("\n=== 3. the agent sees everything (the student never has to re-explain) ===")
        ctx = httpx.get(f"{API}/agent/escalations/{eid}/context", headers=a1, timeout=60).json()
        texts = " | ".join(m["content"] for m in ctx.get("messages", []) if m["role"] == "student")
        check("agent context holds the student's own words", "purchased a course" in texts, f"{len(ctx.get('messages', []))} messages")
        check("agent context has an AI summary and the steps already tried", bool(ctx.get("summary")) and isinstance(ctx.get("tried_steps"), list), f"tried={[t if isinstance(t, str) else t.get('step_id') for t in (ctx.get('tried_steps') or [])][:3]}")

        print("\n=== 4. two agents accept at the very same instant ===")
        res = parallel([lambda: httpx.post(f"{API}/agent/escalations/{eid}/accept", headers=a1, timeout=60),
                        lambda: httpx.post(f"{API}/agent/escalations/{eid}/accept", headers=a2, timeout=60)])
        codes = sorted(r.status_code for r in res)
        check("exactly one agent wins (200) and the other is refused (409)", codes == [200, 409], f"codes={codes}")
        winner, loser = (a1, a2) if res[0].status_code == 200 else (a2, a1)

        print("\n=== 5. ownership after the accept ===")
        esc = cl.get(f"{API}/escalations/{eid}", headers=sA).json()
        check("student sees the escalation accepted and the agent's name", esc.get("status") == "accepted" and bool(esc.get("agent_name")), f"agent={esc.get('agent_name')}")
        check("the other agent cannot read the case", httpx.get(f"{API}/agent/escalations/{eid}/context", headers=loser, timeout=60).status_code == 404, "")
        check("the other agent cannot send messages in it", httpx.post(f"{API}/agent/escalations/{eid}/messages", headers=loser, json={"content": "hi"}, timeout=60).status_code == 404, "")
        check("the other agent cannot resolve it", httpx.post(f"{API}/agent/escalations/{eid}/resolve", headers=loser, json={"note": "taking over now"}, timeout=60).status_code == 404, "")
        check("the other agent cannot reassign it to someone else", httpx.post(f"{API}/agent/escalations/{eid}/assign", headers=loser, json={}, timeout=60).status_code in (403, 404), "")
        m = httpx.post(f"{API}/agent/escalations/{eid}/messages", headers=winner, json={"content": "Hi, I'm looking at your case now."}, timeout=60)
        check("the owning agent can message the student in the SAME conversation", m.status_code == 200, f"HTTP {m.status_code}")
        conv = cl.get(f"{API}/conversations/{cid}", headers=sA).json()
        check("conversation is marked 'human' and the agent message is in it", conv["status"] == "human" and any(x["role"] == "agent" for x in conv["messages"]), f"status={conv['status']}")
        n_before = len(conv["messages"])
        j = cl.post(f"{API}/conversations/{cid}/messages", headers=sA, json={"content": "thanks, still there?"}).json()
        conv2 = cl.get(f"{API}/conversations/{cid}", headers=sA).json()
        check("the AI stays silent while a human owns the case", j["decision"] == "HUMAN" and not any(x["role"] == "assistant" for x in conv2["messages"][n_before:]), f"decision={j['decision']}")

        print("\n=== 6. admin reassignment ===")
        if have_two:
            who =[x for x in httpx.get(f"{API}/agent/agents", headers=adm, timeout=60).json()]
            me_w = httpx.get(f"{API}/agent/me", headers=winner, timeout=60).json()["agent_id"]
            other = next(x["id"] for x in who if x["id"] != me_w and not x["name"].lower().startswith("admin"))
            check("an ordinary agent cannot assign a case to someone else", httpx.post(f"{API}/agent/escalations/{eid}/assign", headers=winner, json={"agent_id": other}, timeout=60).status_code == 403, "")
            ra = httpx.post(f"{API}/agent/escalations/{eid}/assign", headers=adm, json={"agent_id": other}, timeout=60)
            check("an admin can reassign it", ra.status_code == 200, f"HTTP {ra.status_code}")
            owner = loser if ra.status_code == 200 else winner
            check("the new owner can now message; the old owner cannot", httpx.post(f"{API}/agent/escalations/{eid}/messages", headers=owner, json={"content": "I've taken this over."}, timeout=60).status_code == 200
                  and httpx.post(f"{API}/agent/escalations/{eid}/messages", headers=winner, json={"content": "x"}, timeout=60).status_code == 404, "")
        else:
            owner = winner

        print("\n=== 7. resolve ===")
        check("resolve without a real note is refused", httpx.post(f"{API}/agent/escalations/{eid}/resolve", headers=owner, json={"note": "ok"}, timeout=60).status_code == 422, "")
        rr = httpx.post(f"{API}/agent/escalations/{eid}/resolve", headers=owner, json={"note": "Re-synced access and confirmed the course opens."}, timeout=60)
        check("resolve with a note closes the human case and returns the same conversation to the AI", rr.status_code == 200 and rr.json().get("ticket_status") == "resolved"
              and cl.get(f"{API}/conversations/{cid}", headers=sA).json()["status"] == "open", f"HTTP {rr.status_code}")

        print("\n=== 8. reject and cancel ===")
        sC, uC = student("C"); sD, uD = student("D"); uids += [uC, uD]
        cC = cl.post(f"{API}/conversations", headers=sC).json()["id"]
        cl.post(f"{API}/conversations/{cC}/messages", headers=sC, json={"content": "I want to talk to a human"})
        eC = cl.get(f"{API}/conversations/{cC}", headers=sC).json()["escalation"]["id"]
        rj = httpx.post(f"{API}/agent/escalations/{eC}/reject", headers=a1, timeout=60)
        q1 = httpx.get(f"{API}/agent/queue", headers=a1, timeout=60).json()["incoming"]
        q2 = httpx.get(f"{API}/agent/queue", headers=a2, timeout=60).json()["incoming"]
        check("a declined request disappears for that agent only", rj.status_code == 204 and eC not in [x["escalation_id"] for x in q1] and eC in [x["escalation_id"] for x in q2], f"reject HTTP {rj.status_code}")
        check("the other agent can still accept it", httpx.post(f"{API}/agent/escalations/{eC}/accept", headers=a2, timeout=60).status_code == 200, "")
        cD = cl.post(f"{API}/conversations", headers=sD).json()["id"]
        cl.post(f"{API}/conversations/{cD}/messages", headers=sD, json={"content": "I want to talk to a human"})
        eD = cl.get(f"{API}/conversations/{cD}", headers=sD).json()["escalation"]["id"]
        cx = cl.post(f"{API}/escalations/{eD}/cancel", headers=sD)
        check("student can cancel a pending request; an agent can then no longer accept it", cx.status_code == 200 and httpx.post(f"{API}/agent/escalations/{eD}/accept", headers=a1, timeout=60).status_code == 409, f"cancel HTTP {cx.status_code}")
        cl.close()
    finally:
        with SessionLocal() as db:
            db.execute(delete(SupportTicket).where(SupportTicket.student_id.in_(uids)))
            db.execute(delete(User).where(User.id.in_(uids)))
            db.commit()
        time.sleep(0.2)
    ok = sum(1 for _, v, _ in checks if v)
    print(f"\n{ok}/{len(checks)} checks passed" + ("" if ok == len(checks) else "; FAILED: " + "; ".join(n for n, v, _ in checks if not v)))
    return 0 if ok == len(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
