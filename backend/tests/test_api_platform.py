"""HTTP-level checks of the new routes: auth, consent gating, no key leaks, ownership, Developer-Mode permissions, read-only diagnostic token."""
import json
import uuid

import pytest
from sqlalchemy import delete

from app.core.rate_limit import limiter
from app.core.security import create_diag_refresh_token
from app.config import get_settings
from app.db.models import Incident, User
from app.db.session import SessionLocal


def setup_function():
    limiter.reset()


def register(client, email):
    r = client.post("/api/v1/auth/register", json={"email": email, "name": "T", "password": "password123"})
    assert r.status_code == 201
    return {"Authorization": f"Bearer {r.json()['access_token']}"}, r.json()["user"]["id"]


@pytest.fixture()
def two_students(client):
    emails = [f"t-{uuid.uuid4().hex[:8]}@example.com" for _ in range(2)]
    yield [register(client, e) for e in emails]
    with SessionLocal() as db:
        db.execute(delete(User).where(User.email.in_(emails)))
        db.commit()


def test_models_require_login_and_always_list_gemma_without_leaking_keys(client, two_students):
    assert client.get("/api/v1/assistant/models").status_code == 401
    h, _ = two_students[0]
    r = client.get("/api/v1/assistant/models", headers=h)
    assert r.status_code == 200
    body = r.json()
    ids = {p["id"] for p in body["providers"]}
    assert {"gemma-local", "groq", "gemini-flash", "gemini-pro", "openrouter", "custom"} <= ids
    gemma = next(p for p in body["providers"] if p["id"] == "gemma-local")
    assert gemma["local"] is True and gemma["configured"] is True
    s = get_settings()
    for secret in (s.groq_api_key, s.gemini_api_key, s.openrouter_api_key, s.custom_llm_api_key, s.livekit_api_secret):
        if secret:
            assert secret not in r.text
    assert "api_key" not in r.text.lower()


def test_model_choice_rules(client, two_students):
    h, _ = two_students[0]
    put = lambda **b: client.put("/api/v1/assistant/settings", json=b, headers=h)  # noqa: E731
    assert put(model="no-such-model", set_model=True).status_code == 422
    r = put(model="gemini-flash", set_model=True)       # no key configured in this environment
    if not get_settings().gemini_api_key:
        assert r.status_code == 409 and "credentials" in r.json()["detail"]
    assert put(model="gemma-local", set_model=True).json()["model"] == "gemma-local"
    assert put(set_model=True, model=None).json()["model"] is None        # back to the default
    assert put(diagnostics_consent=True).json()["diagnostics_consent"] is True
    assert put(diagnostics_consent=False).json()["diagnostics_consent"] is False


def test_telemetry_needs_login_consent_and_limits_batch_size(client, two_students):
    h, _ = two_students[0]
    ev = {"kind": "mic_error", "payload": {"name": "NotAllowedError"}, "page": "/mock-interview"}
    assert client.post("/api/v1/telemetry/events", json={"session_id": "abcd", "events": [ev]}).status_code == 401
    r = client.post("/api/v1/telemetry/events", json={"session_id": "abcd", "events": [ev]}, headers=h)
    assert r.status_code == 202 and r.json()["accepted"] == 0 and r.json()["reason"] == "no_consent"
    client.put("/api/v1/assistant/settings", json={"diagnostics_consent": True}, headers=h)
    r = client.post("/api/v1/telemetry/events", json={"session_id": "abcd", "events": [ev]}, headers=h)
    assert r.status_code == 202 and r.json()["accepted"] == 1 and len(r.json()["incidents"]) == 1
    assert client.post("/api/v1/telemetry/events", json={"session_id": "abcd", "events": [ev] * 51}, headers=h).status_code == 422


def test_students_only_see_and_act_on_their_own_incidents(client, two_students):
    (ha, _), (hb, _) = two_students
    client.put("/api/v1/assistant/settings", json={"diagnostics_consent": True}, headers=ha)
    client.post("/api/v1/telemetry/events", headers=ha, json={"session_id": "abcd", "events": [{"kind": "mic_error", "payload": {"name": "NotAllowedError"}, "page": "/mock-interview"}]})
    mine = client.get("/api/v1/incidents/mine", headers=ha).json()["items"]
    assert len(mine) == 1
    iid = mine[0]["id"]
    assert client.get("/api/v1/incidents/mine", headers=hb).json()["items"] == []
    assert client.post(f"/api/v1/incidents/{iid}/respond", json={"response": "dismiss"}, headers=hb).status_code == 404
    assert client.get(f"/api/v1/incidents/{iid}/screenshot", headers=hb).status_code == 404
    assert client.post(f"/api/v1/incidents/{iid}/approve", json={"action_id": "x"}, headers=ha).status_code == 409   # nothing awaits approval
    assert client.post(f"/api/v1/incidents/{iid}/respond", json={"response": "bogus"}, headers=ha).status_code == 422


def test_staff_views_and_developer_mode_are_closed_to_students(client, two_students):
    h, _ = two_students[0]
    assert client.get("/api/v1/incidents", headers=h).status_code == 403
    assert client.get(f"/api/v1/incidents/{uuid.uuid4()}/full", headers=h).status_code == 403
    for path in ("/dev/status", "/dev/scenarios"):
        assert client.get("/api/v1" + path, headers=h).status_code == 403
    assert client.post("/api/v1/dev/evaluate", headers=h).status_code == 403
    assert client.delete("/api/v1/dev/fixtures", headers=h).status_code == 403
    assert client.get("/api/v1/dev/scenarios").status_code == 401


def test_browser_agent_session_is_read_only(client, two_students):
    _, uid = two_students[0]
    tok = create_diag_refresh_token(uuid.UUID(uid), "student", 5)
    client.cookies.set("resolveiq_refresh", tok)
    try:
        r = client.post("/api/v1/auth/refresh")
        assert r.status_code == 200 and r.json()["diagnostic"] is True
        dh = {"Authorization": f"Bearer {r.json()['access_token']}"}
        assert client.get("/api/v1/assistant/models", headers=dh).status_code == 200            # can look
        assert client.put("/api/v1/assistant/settings", json={"diagnostics_consent": False}, headers=dh).status_code == 403   # cannot change anything
        assert client.post("/api/v1/telemetry/events", json={"session_id": "abcd", "events": []}, headers=dh).status_code == 403
    finally:
        client.cookies.clear()


def test_platform_catalog_is_public_but_playback_is_authorised(client, two_students):
    h, _ = two_students[0]
    assert client.get("/api/v1/platform/courses").status_code == 200
    assert client.get("/api/v1/platform/lessons/FULLSTACK-101-L2/playback").status_code == 401
    r = client.get("/api/v1/platform/lessons/FULLSTACK-101-L2/playback", headers=h)        # a brand-new student has no access
    assert r.status_code == 403 and r.json()["detail"]["code"]
    assert client.get("/api/v1/platform/lessons/NOPE/playback", headers=h).status_code == 404
