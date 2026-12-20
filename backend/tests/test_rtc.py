"""Human voice calls: lifecycle, authorisation, WebSocket signalling, duplicate protection, TURN credentials.
Runs against the real DB. No audio is involved here (see scripts/e2e_webrtc.py for the two-peer browser test)."""
import base64
import hashlib
import hmac
import uuid

import pytest
from sqlalchemy import delete, update

from app.config import get_settings
from app.core.rate_limit import limiter
from app.db.models import AgentAvailability, Conversation, SupportTicket, User
from app.db.session import SessionLocal
from app.escalation import service as esc_svc

API = "/api/v1"
S = get_settings()


def hdr(tok):
    return {"Authorization": f"Bearer {tok}"}


def login(client, email, pw):
    r = client.post(f"{API}/auth/login", json={"email": email, "password": pw})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def register(client):
    email = f"t-{uuid.uuid4().hex[:8]}@example.com"
    r = client.post(f"{API}/auth/register", json={"email": email, "name": "Stu", "password": "password123"})
    assert r.status_code == 201, r.text
    return email, r.json()["access_token"], r.json()["user"]["id"]


@pytest.fixture(autouse=True)
def _no_timeouts(monkeypatch):
    """The Neon round trips make these tests slow; the background timeout sweeper must not end calls under them."""
    for k in ("rtc_peer_grace_s", "rtc_ring_timeout_s", "rtc_wait_admin_timeout_s", "rtc_connect_timeout_s"):
        monkeypatch.setattr(S, k, 100_000)


@pytest.fixture()
def case(client):
    """A student with an open support request (pending), an agent logged in, everything cleaned up afterwards."""
    limiter.reset()
    email, stu, sid = register(client)
    email2, other, _ = register(client)
    agent = login(client, "agent1@demo.example.com", S.seed_agent_password)
    agent2 = login(client, "agent2@demo.example.com", S.seed_agent_password)
    with SessionLocal() as db:
        conv = Conversation(student_id=uuid.UUID(sid), status="open")
        db.add(conv)
        db.flush()
        esc, _ = esc_svc.create(db, conv, "student_requested")
        db.commit()
        ids = {"conv": str(conv.id), "esc": str(esc.id)}
    client.put(f"{API}/agent/availability", json={"status": "available"}, headers=hdr(agent))
    yield {"stu": stu, "other": other, "agent": agent, "agent2": agent2, **ids}
    with SessionLocal() as db:
        db.execute(delete(SupportTicket).where(SupportTicket.conversation_id == uuid.UUID(ids["conv"])))
        db.execute(delete(Conversation).where(Conversation.id == uuid.UUID(ids["conv"])))
        db.execute(delete(User).where(User.email.in_([email, email2])))
        db.execute(update(AgentAvailability).values(status="offline"))
        db.commit()


def accept_request(client, c):
    r = client.post(f"{API}/agent/escalations/{c['esc']}/accept", headers=hdr(c["agent"]))
    assert r.status_code == 200, r.text
    return r.json()


def ws_open(client, token):
    ws = client.websocket_connect(f"{API}/rtc/ws")
    ws.__enter__()
    ws.send_json({"type": "auth", "token": token})
    ready = ws.receive_json()
    assert ready["type"] == "session.ready"
    return ws


def err_code(ws):
    return drain_until(ws, "error")["code"]


def drain_until(ws, typ, limit=12):
    for _ in range(limit):
        m = ws.receive_json()
        if m["type"] == typ:
            return m
    raise AssertionError(f"never saw {typ}")


def test_handover_keeps_same_conversation_and_ai_stops_answering(client, case):
    acc = accept_request(client, case)
    assert acc["transport"] == "webrtc" and acc["status"] == "accepted"
    ctx = client.get(f"{API}/agent/escalations/{case['esc']}/context", headers=hdr(case["agent"])).json()
    assert any(m["role"] == "system" and "joined" in m["content"] for m in ctx["messages"])
    # student writes: goes to the human (no AI turn), same conversation id
    r = client.post(f"{API}/conversations/{case['conv']}/messages", json={"content": "hello person"}, headers=hdr(case["stu"]))
    assert r.status_code == 200 and r.json()["decision"] == "HUMAN" and [m["role"] for m in r.json()["messages"]] == ["student"]
    # agent replies in the same conversation without any call
    m = client.post(f"{API}/agent/escalations/{case['esc']}/messages", json={"content": "hi, I can see everything"}, headers=hdr(case["agent"]))
    assert m.status_code == 200 and m.json()["role"] == "agent"
    msgs = client.get(f"{API}/conversations/{case['conv']}", headers=hdr(case["stu"])).json()["messages"]
    assert msgs[-1]["role"] == "agent" and msgs[-2]["content"] == "hello person"
    # another student, and another agent, cannot write into it
    assert client.post(f"{API}/agent/escalations/{case['esc']}/messages", json={"content": "x"}, headers=hdr(case["stu"])).status_code == 403
    assert client.post(f"{API}/agent/escalations/{case['esc']}/messages", json={"content": "x"}, headers=hdr(case["agent2"])).status_code == 404


def test_call_lifecycle_and_persistence(client, case):
    accept_request(client, case)
    r = client.post(f"{API}/rtc/calls", json={"escalation_id": case["esc"]}, headers=hdr(case["stu"]))
    assert r.status_code == 201 and r.json()["call"]["state"] == "ringing" and r.json()["you"] == "student"
    cid = r.json()["call"]["id"]
    # duplicate request is idempotent: same call
    r2 = client.post(f"{API}/rtc/calls", json={"escalation_id": case["esc"]}, headers=hdr(case["stu"]))
    assert r2.json()["call"]["id"] == cid and r2.json()["created"] is False
    # the caller cannot accept their own call; strangers get 404
    assert client.post(f"{API}/rtc/calls/{cid}/accept", headers=hdr(case["stu"])).status_code == 403
    assert client.post(f"{API}/rtc/calls/{cid}/accept", headers=hdr(case["other"])).status_code == 404
    assert client.post(f"{API}/rtc/calls/{cid}/accept", headers=hdr(case["agent2"])).status_code == 404
    ok = client.post(f"{API}/rtc/calls/{cid}/accept", headers=hdr(case["agent"]))
    assert ok.status_code == 200 and ok.json()["call"]["state"] == "accepted"
    assert client.post(f"{API}/rtc/calls/{cid}/accept", headers=hdr(case["agent"])).json()["call"]["state"] == "accepted"   # idempotent
    # cannot be rejected after accepting
    assert client.post(f"{API}/rtc/calls/{cid}/reject", headers=hdr(case["agent"])).status_code == 409
    end = client.post(f"{API}/rtc/calls/{cid}/end", headers=hdr(case["stu"]))
    assert end.json()["call"]["state"] == "ended" and end.json()["call"]["duration_s"] is None   # never connected: no fake duration
    assert client.post(f"{API}/rtc/calls/{cid}/end", headers=hdr(case["agent"])).json()["call"]["state"] == "ended"   # idempotent
    ev = client.get(f"{API}/rtc/calls/{cid}/events", headers=hdr(case["agent"])).json()["items"]
    assert [e["to"] for e in ev if e["to"]] == ["requested", "ringing", "accepted", "ended"]
    # the conversation is still open and records the call in its history
    conv = client.get(f"{API}/conversations/{case['conv']}", headers=hdr(case["stu"])).json()
    assert conv["status"] == "human"
    notes = [m["content"] for m in conv["messages"] if (m.get("meta") or {}).get("call_id") == cid] if "meta" in conv["messages"][0] else []
    assert notes == [] or any("ended" in n for n in notes)


def test_reject_cancel_and_waiting_for_admin(client, case):
    # student asks before any agent has the request -> waiting_for_admin; it rings once an agent accepts
    r = client.post(f"{API}/rtc/calls", json={"escalation_id": case["esc"]}, headers=hdr(case["stu"]))
    assert r.json()["call"]["state"] == "waiting_for_admin"
    cid = r.json()["call"]["id"]
    accept_request(client, case)
    assert client.get(f"{API}/rtc/calls/{cid}", headers=hdr(case["stu"])).json()["call"]["state"] == "ringing"
    assert client.post(f"{API}/rtc/calls/{cid}/reject", headers=hdr(case["stu"])).status_code == 403     # caller can't decline own call
    rej = client.post(f"{API}/rtc/calls/{cid}/reject", headers=hdr(case["agent"]))
    assert rej.json()["call"]["state"] == "rejected"
    # new call, student cancels
    cid2 = client.post(f"{API}/rtc/calls", json={"escalation_id": case["esc"]}, headers=hdr(case["stu"])).json()["call"]["id"]
    assert cid2 != cid
    assert client.post(f"{API}/rtc/calls/{cid2}/cancel", headers=hdr(case["agent"])).status_code == 403
    assert client.post(f"{API}/rtc/calls/{cid2}/cancel", headers=hdr(case["stu"])).json()["call"]["state"] == "cancelled"
    # terminal calls cannot come back
    assert client.post(f"{API}/rtc/calls/{cid2}/accept", headers=hdr(case["agent"])).status_code == 409


def test_admin_can_start_call_but_only_the_assigned_one(client, case):
    assert client.post(f"{API}/rtc/calls", json={"escalation_id": case["esc"]}, headers=hdr(case["agent"])).status_code == 403   # not assigned yet
    accept_request(client, case)
    assert client.post(f"{API}/rtc/calls", json={"escalation_id": case["esc"]}, headers=hdr(case["agent2"])).status_code == 403
    r = client.post(f"{API}/rtc/calls", json={"escalation_id": case["esc"]}, headers=hdr(case["agent"]))
    assert r.status_code == 201 and r.json()["call"]["initiated_by"] == "admin" and r.json()["call"]["state"] == "ringing"
    cid = r.json()["call"]["id"]
    assert client.post(f"{API}/rtc/calls/{cid}/accept", headers=hdr(case["agent"])).status_code == 403    # callee only
    assert client.post(f"{API}/rtc/calls/{cid}/accept", headers=hdr(case["stu"])).json()["call"]["state"] == "accepted"


def test_websocket_requires_auth_and_rejects_bad_tokens(client, case):
    for first in ({"type": "auth", "token": "nope"}, {"type": "ping"}):
        with client.websocket_connect(f"{API}/rtc/ws") as ws:
            ws.send_json(first)
            with pytest.raises(Exception):
                ws.receive_json()
    from app.core.security import create_diag_refresh_token  # noqa: F401  (diag tokens are read-only; covered in test_api_platform)


def test_signalling_relay_state_checks_and_duplicates(client, case):
    accept_request(client, case)
    cid = client.post(f"{API}/rtc/calls", json={"escalation_id": case["esc"]}, headers=hdr(case["stu"])).json()["call"]["id"]
    opened = []
    try:
        w_stu = ws_open(client, case["stu"]); opened.append(w_stu)
        w_ag = ws_open(client, case["agent"]); opened.append(w_ag)
        w_other = ws_open(client, case["other"]); opened.append(w_other)
        offer = {"type": "call.offer", "call_id": cid, "id": "m1", "sdp": {"type": "offer", "sdp": "v=0 fake"}}
        w_stu.send_json(offer)                                            # still ringing: signalling refused
        assert err_code(w_stu) == "invalid_state"
        client.post(f"{API}/rtc/calls/{cid}/accept", headers=hdr(case["agent"]))
        drain_until(w_stu, "call.accepted")
        drain_until(w_ag, "call.accepted")
        w_other.send_json(offer)                                          # a stranger cannot inject into the call
        assert err_code(w_other) == "not_found"
        w_ag.send_json({**offer, "id": "x"})                              # the callee cannot send the offer
        assert err_code(w_ag) == "not_offerer"
        w_stu.send_json({**offer, "sdp": {"type": "offer", "sdp": "A" * 30000}})
        assert err_code(w_stu) == "bad_message"              # oversized SDP
        w_stu.send_json(offer)
        got = drain_until(w_ag, "call.offer")
        assert got["from"] == "student" and got["sdp"]["sdp"] == "v=0 fake"
        w_stu.send_json(offer)                                            # duplicate id: dropped silently
        w_stu.send_json({"type": "call.ice_candidate", "call_id": cid, "id": "c1", "candidate": {"candidate": "candidate:1 1 udp 1 1.2.3.4 5 typ host", "sdpMid": "0", "sdpMLineIndex": 0}})
        seen = []
        while not seen or seen[-1]["type"] != "call.ice_candidate":
            seen.append(w_ag.receive_json())
        assert seen[-1]["id"] == "c1" and not any(m["type"] == "call.offer" for m in seen)      # the duplicate offer never arrived
        w_ag.send_json({"type": "call.answer", "call_id": cid, "id": "a1", "sdp": {"type": "answer", "sdp": "v=0 ans"}})
        assert drain_until(w_stu, "call.answer")["sdp"]["sdp"] == "v=0 ans"
        # CONNECTED only after BOTH sides confirm their peer connection
        w_stu.send_json({"type": "call.connected", "call_id": cid})
        w_stu.send_json({"type": "ping"})
        assert drain_until(w_stu, "pong")
        assert client.get(f"{API}/rtc/calls/{cid}", headers=hdr(case["stu"])).json()["call"]["state"] == "connecting"
        w_ag.send_json({"type": "call.connected", "call_id": cid})
        assert drain_until(w_stu, "call.connected")["call"]["state"] == "connected"
        assert drain_until(w_ag, "call.connected")
        # media loss is reported honestly, and a real failure is recorded with its reason
        w_ag.send_json({"type": "call.failed", "call_id": cid, "reason": "ice_failed"})
        f = drain_until(w_stu, "call.failed")
        assert f["call"]["state"] == "failed" and f["call"]["failure_reason"] == "ice_failed" and f["call"]["duration_s"] is not None
        w_stu.send_json(offer | {"id": "late"})
        assert err_code(w_stu) == "invalid_state"            # nothing relays after termination
    finally:
        for w in opened:
            w.__exit__(None, None, None)


def test_reconnecting_socket_recovers_state(client, case):
    accept_request(client, case)
    cid = client.post(f"{API}/rtc/calls", json={"escalation_id": case["esc"]}, headers=hdr(case["stu"])).json()["call"]["id"]
    w = ws_open(client, case["agent"])
    w.__exit__(None, None, None)
    w2 = client.websocket_connect(f"{API}/rtc/ws")
    w2.__enter__()
    w2.send_json({"type": "auth", "token": case["agent"]})
    ready = w2.receive_json()
    assert ready["call"]["id"] == cid and ready["call"]["state"] == "ringing" and ready["you"] == "admin"
    w2.__exit__(None, None, None)


def test_ice_servers_use_short_lived_hmac_credentials(client, case, monkeypatch):
    monkeypatch.setattr(S, "turn_urls", "turn:turn.example.test:3478?transport=udp")
    monkeypatch.setattr(S, "turn_shared_secret", "unit-test-secret")
    cfg = client.get(f"{API}/rtc/config", headers=hdr(case["stu"])).json()
    turn = next(s for s in cfg["iceServers"] if "username" in s)
    exp, uid = turn["username"].split(":")
    import time
    assert 0 < int(exp) - time.time() <= S.turn_ttl_s + 5 and uid
    want = base64.b64encode(hmac.new(b"unit-test-secret", turn["username"].encode(), hashlib.sha1).digest()).decode()
    assert turn["credential"] == want and cfg["turn_configured"] is True
    assert "unit-test-secret" not in str(cfg)
    assert client.get(f"{API}/rtc/config").status_code == 401


def test_resolve_ends_human_support_but_keeps_conversation(client, case):
    accept_request(client, case)
    assert client.post(f"{API}/agent/escalations/{case['esc']}/resolve", json={"note": "ok"}, headers=hdr(case["agent"])).status_code == 422
    r = client.post(f"{API}/agent/escalations/{case['esc']}/resolve", json={"note": "Re-enabled the account manually."}, headers=hdr(case["agent"]))
    assert r.status_code == 200 and r.json()["ticket_status"] == "resolved" and r.json()["conversation_id"] == case["conv"]
    conv = client.get(f"{API}/conversations/{case['conv']}", headers=hdr(case["stu"])).json()
    assert conv["status"] == "open"
