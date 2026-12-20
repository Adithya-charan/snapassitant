"""End-to-end student -> AI -> escalation -> agent -> LiveKit flow against the real DB, embeddings, LLM and LiveKit.
Creates data in the dev database and removes it afterwards."""
import asyncio
import time

import pytest
from sqlalchemy import delete, select, update

from app.config import get_settings
from app.core.rate_limit import limiter
from app.db.models import AgentAvailability, Conversation, SupportTicket, WebhookDelivery
from app.db.session import SessionLocal

S = get_settings()
LK = bool(S.livekit_url and S.livekit_api_key and S.livekit_api_secret) and S.call_transport == "livekit"   # legacy LiveKit path
API = "/api/v1"


def login(client, email, password):
    r = client.post(f"{API}/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="module")
def ctx(client):
    limiter.reset()
    ids = {"convs": []}
    yield ids
    with SessionLocal() as db:  # cleanup: tickets use SET NULL on conversation delete, so delete them explicitly
        for cid in ids["convs"]:
            db.execute(delete(SupportTicket).where(SupportTicket.conversation_id == cid))
            db.execute(delete(Conversation).where(Conversation.id == cid))
        db.execute(delete(WebhookDelivery).where(WebhookDelivery.target == "n8n"))
        db.execute(update(AgentAvailability).values(status="offline"))
        db.commit()


def send(client, h, cid, text):
    r = client.post(f"{API}/conversations/{cid}/messages", json={"content": text}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def assistant(res):
    return next(m for m in res["messages"] if m["role"] == "assistant")


def test_full_student_journey(client, ctx):
    stu = login(client, "student1@demo.example.com", S.seed_student_password)
    cid = client.post(f"{API}/conversations", headers=stu).json()["id"]
    ctx["convs"].append(cid)
    ctx["cid"], ctx["stu"] = cid, stu

    # 1-4: grounded answer from the KB, with source + deterministic account check
    r1 = send(client, stu, cid, "I purchased a course, but I cannot access it.")
    a1 = assistant(r1)
    assert r1["decision"] == "ANSWER" and a1["sources"]
    assert "confirmed" in a1["content"]                      # from platform data, not the LLM
    assert r1["issue"]["attempts"][0]["step_id"] == "access-relogin"

    # 5-7: student reports failure -> ledger updated, DIFFERENT step suggested
    r2 = send(client, stu, cid, "I already tried that twice, nothing changed")
    a2 = assistant(r2)
    outcomes = {a["step_id"]: a["outcome"] for a in r2["issue"]["attempts"]}
    assert outcomes["access-relogin"] == "failed"
    assert a2["meta"]["step"]["step_id"] != "access-relogin"
    assert "log out" not in a2["meta"]["step"]["title"].lower()

    # button path = same code path
    step2 = a2["meta"]["step"]["step_id"]
    r3 = client.post(f"{API}/conversations/{cid}/steps/{step2}/outcome", json={"outcome": "failed"}, headers=stu).json()
    shown = [assistant(r3)["meta"]["step"]["step_id"]]
    assert shown[0] not in ("access-relogin", step2)

    # context + history persisted
    d = client.get(f"{API}/conversations/{cid}", headers=stu).json()
    assert len(d["messages"]) >= 6 and d["issue"]["category"] == "course_access"

    # 8: human request
    r4 = send(client, stu, cid, "I don't want to talk to a bot, connect me to a real person")
    assert r4["decision"] == "ESCALATE" and r4["escalation"]["reason"] == "user_request"
    ctx["esc"] = r4["escalation"]["id"]
    assert r4["escalation"]["agents_available"] is False      # nobody online yet


def test_isolation_between_students(client, ctx):
    other = login(client, "student2@demo.example.com", S.seed_student_password)
    assert client.get(f"{API}/conversations/{ctx['cid']}", headers=other).status_code == 404
    assert client.get(f"{API}/escalations/{ctx['esc']}", headers=other).status_code == 404
    assert client.get(f"{API}/agent/queue", headers=other).status_code == 403
    assert client.get(f"{API}/analytics/overview", headers=other).status_code == 403


def test_agent_sees_full_context_and_accepts(client, ctx):
    ag = login(client, "agent1@demo.example.com", S.seed_agent_password)
    ag2 = login(client, "agent2@demo.example.com", S.seed_agent_password)
    assert client.put(f"{API}/agent/availability", json={"status": "available"}, headers=ag).status_code == 200
    assert client.put(f"{API}/agent/availability", json={"status": "available"}, headers=ag2).status_code == 200

    # student's availability check now sees an agent
    assert client.get(f"{API}/escalations/availability", headers=ctx["stu"]).json()["agents_available"] is True

    q = client.get(f"{API}/agent/queue", headers=ag).json()
    card = next(c for c in q["incoming"] if c["escalation_id"] == ctx["esc"])
    assert "Log out and log in again" in card["summary"] and "Already tried" in card["summary"]
    assert any(t["outcome"] == "failed" for t in card["tried_steps"])

    full = client.get(f"{API}/agent/escalations/{ctx['esc']}/context", headers=ag).json()
    assert len(full["messages"]) >= 7 and full["account_facts"]["payment_status"] == "success"

    # two agents race for the same call: exactly one wins
    r_a = client.post(f"{API}/agent/escalations/{ctx['esc']}/accept", headers=ag)
    r_b = client.post(f"{API}/agent/escalations/{ctx['esc']}/accept", headers=ag2)
    assert sorted([r_a.status_code, r_b.status_code]) == [200, 409]
    winner = ag if r_a.status_code == 200 else ag2
    loser = ag2 if winner is ag else ag
    ctx["winner"], ctx["loser"] = winner, loser
    call = (r_a if r_a.status_code == 200 else r_b).json()
    ctx["call_id"] = call["call_id"]
    if LK:
        assert call["call_status"] == "ringing" and call["room"].startswith("resolveiq-")
    else:                                   # default WebRTC transport: accepting only claims the request; calls are placed via /rtc
        assert call["transport"] == "webrtc" and call["status"] == "accepted"


@pytest.mark.skipif(not LK, reason="legacy LiveKit path (CALL_TRANSPORT=livekit + credentials)")
def test_tokens_and_real_media_connection(client, ctx):
    from livekit import rtc

    t_stu = client.get(f"{API}/calls/{ctx['call_id']}/token", headers=ctx["stu"]).json()
    t_ag = client.get(f"{API}/calls/{ctx['call_id']}/token", headers=ctx["winner"]).json()
    assert client.get(f"{API}/calls/{ctx['call_id']}/token", headers=ctx["loser"]).status_code == 404   # not their call
    other = login(client, "student2@demo.example.com", S.seed_student_password)
    assert client.get(f"{API}/calls/{ctx['call_id']}/token", headers=other).status_code == 404
    assert t_stu["role"] == "student" and t_ag["role"] == "agent" and t_stu["room"] == t_ag["room"]

    async def join():
        a, b = rtc.Room(), rtc.Room()
        await a.connect(t_stu["url"], t_stu["token"])
        await b.connect(t_ag["url"], t_ag["token"])
        await asyncio.sleep(2)
        seen = ({p.identity.split(":")[0] for p in a.remote_participants.values()}, {p.identity.split(":")[0] for p in b.remote_participants.values()})
        await a.disconnect()
        await b.disconnect()
        return seen

    seen_by_student, seen_by_agent = asyncio.run(join())
    assert seen_by_student == {"agent"} and seen_by_agent == {"student"}

    end = client.post(f"{API}/calls/{ctx['call_id']}/end", headers=ctx["stu"]).json()
    assert end["status"] in ("ended", "missed")
    assert client.get(f"{API}/calls/{ctx['call_id']}/token", headers=ctx["stu"]).status_code == 409


def test_ticket_requires_resolution_note(client, ctx):
    ag = ctx.get("winner") or login(client, "agent1@demo.example.com", S.seed_agent_password)
    tickets = client.get(f"{API}/tickets", headers=ag).json()
    t = next(t for t in tickets if t["conversation_id"] == ctx["cid"])
    assert client.patch(f"{API}/tickets/{t['id']}", json={"status": "resolved"}, headers=ag).status_code == 422
    assert client.post(f"{API}/tickets/{t['id']}/notes", json={"note": "Manually granted access."}, headers=ag).status_code == 200
    done = client.patch(f"{API}/tickets/{t['id']}", json={"status": "resolved"}, headers=ag)
    assert done.status_code == 200 and done.json()["status"] == "resolved"
    assert client.patch(f"{API}/tickets/{t['id']}", json={"status": "closed"}, headers=ctx["stu"]).status_code == 403


def test_no_agent_available_offers_callback(client, ctx):
    stu = login(client, "student2@demo.example.com", S.seed_student_password)
    cid = client.post(f"{API}/conversations", headers=stu).json()["id"]
    ctx["convs"].append(cid)
    with SessionLocal() as db:
        db.execute(update(AgentAvailability).values(status="offline"))
        db.commit()
    r = client.post(f"{API}/escalations", json={"conversation_id": cid}, headers=stu).json()
    assert r["status"] == "pending" and r["agents_available"] is False
    bad = client.post(f"{API}/escalations/{r['id']}/callback", json={"phone": "abc"}, headers=stu)
    assert bad.status_code == 422
    cb = client.post(f"{API}/escalations/{r['id']}/callback", json={"phone": "+91 98765 43210", "preferred_time": "tomorrow 10am"}, headers=stu).json()
    assert cb["status"] == "callback" and cb["ticket_id"]
    with SessionLocal() as db:   # n8n not configured: recorded as skipped, never faked as sent
        st = db.scalars(select(WebhookDelivery.status).where(WebhookDelivery.event == "callback.requested")).all()
        assert st and set(st) == {"skipped_not_configured"}
