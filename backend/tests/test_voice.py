"""Live checks against Sarvam (STT/TTS), Groq (realtime LLM) and Beyond Presence. Skipped, never faked, without credentials."""
import pytest
from sqlalchemy import delete

from app.config import get_settings
from app.core.rate_limit import limiter
from app.db.models import Conversation
from app.db.session import SessionLocal

S = get_settings()
API = "/api/v1"
needs_sarvam = pytest.mark.skipif(not S.sarvam_api_key, reason="Sarvam not configured")


def login(client):
    r = client.post(f"{API}/auth/login", json={"email": "student1@demo.example.com", "password": S.seed_student_password})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(autouse=True)
def _reset():
    limiter.reset()


@needs_sarvam
@pytest.mark.parametrize("lang,text", [("en", "I purchased a course but I cannot access it."),
                                       ("hi", "मैंने कोर्स खरीदा है लेकिन मैं उसे खोल नहीं पा रहा हूँ।"),
                                       ("te", "నేను కోర్సు కొన్నాను కానీ దానిని తెరవలేకపోతున్నాను.")])
def test_tts_then_stt_roundtrip(client, lang, text):
    h = login(client)
    wav = client.post(f"{API}/voice/speak", json={"text": text, "language": lang}, headers=h)
    assert wav.status_code == 200 and wav.headers["content-type"] == "audio/wav" and wav.content[:4] == b"RIFF"
    back = client.post(f"{API}/voice/transcribe", files={"file": ("a.wav", wav.content, "audio/wav")}, data={"language": lang}, headers=h)
    assert back.status_code == 200, back.text
    heard = back.json()["transcript"]
    norm = lambda s: "".join(c for c in s.lower() if c.isalnum())
    assert norm(heard) == norm(text) or len(set(norm(heard)) & set(norm(text))) / len(set(norm(text))) > 0.85


def test_voice_input_validation(client):
    h = login(client)
    assert client.post(f"{API}/voice/transcribe", files={"file": ("a.wav", b"x" * 10, "audio/wav")}, data={"language": "en"}, headers=h).status_code == 422
    assert client.post(f"{API}/voice/speak", json={"text": "hi", "language": "fr"}, headers=h).status_code in (502, 503)
    assert client.post(f"{API}/voice/speak", json={"text": ""}, headers=h).status_code == 422
    assert client.post(f"{API}/voice/speak", json={"text": "hi"}).status_code == 401


@needs_sarvam
@pytest.mark.skipif(not S.groq_api_key, reason="Groq not configured")
def test_voice_turn_uses_groq_realtime_and_grounding(client):
    h = login(client)
    cid = client.post(f"{API}/conversations", headers=h).json()["id"]
    try:
        wav = client.post(f"{API}/voice/speak", json={"text": "How do I reset my password?"}, headers=h).content
        r = client.post(f"{API}/voice/conversations/{cid}/turn", files={"file": ("a.wav", wav, "audio/wav")}, data={"language": "en"}, headers=h)
        assert r.status_code == 200, r.text
        msgs = r.json()["messages"]
        user_msg = next(m for m in msgs if m["role"] == "student")
        bot = next(m for m in msgs if m["role"] == "assistant")
        assert user_msg["modality"] == "voice" and "password" in user_msg["content"].lower()
        assert bot["sources"] and bot["meta"]["grounding"].split(":")[0] in ("llm_ok", "extractive")   # same guardrails as text path
    finally:
        with SessionLocal() as db:
            db.execute(delete(Conversation).where(Conversation.id == cid)); db.commit()


@pytest.mark.skipif(not (S.bey_api_key and S.bey_avatar_id and S.livekit_url), reason="Beyond Presence/LiveKit not configured")
def test_avatar_session_starts_and_ends(client):
    h = login(client)
    r = client.post(f"{API}/voice/avatar/session", headers=h)
    assert r.status_code == 200, r.text
    j = r.json()
    try:
        assert j["room"].startswith("resolveiq-avatar-") and j["token"] and j["url"].startswith("wss://")
    finally:
        assert client.post(f"{API}/voice/avatar/session/{j['session_id']}/end", params={"room": j["room"]}, headers=h).status_code == 204


def test_languages_reports_availability(client):
    d = client.get(f"{API}/voice/languages", headers=login(client)).json()
    assert {l["code"] for l in d["languages"]} == {"en", "hi", "te"} and d["voice_available"] == bool(S.sarvam_api_key)
