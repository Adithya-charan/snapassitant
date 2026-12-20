"""Beyond Presence avatar: everything that can be proven without spending provider minutes.
(The real-session proof - avatar video + audio frames while speech is streamed to it - is scripts/e2e_avatar_real.py, evidence in
docs/audit/evidence/avatar-real-session.txt; it costs real avatar seconds, so it is not part of the default test run.)"""
import io
import json
import math
import struct
import threading
import types
import uuid
import wave

import jwt
import numpy as np
import pytest

from app.avatar import pcm as pcm_mod
from app.avatar import service as svc
from app.config import get_settings
from app.core.rate_limit import limiter
from app.integrations import livekit as lkint

S = get_settings()
API = "/api/v1"
needs_livekit = pytest.mark.skipif(not (S.livekit_url and S.livekit_api_key and S.livekit_api_secret), reason="LiveKit not configured")


def wav_bytes(seconds=1.0, rate=16000, channels=1, width=2, freq=440.0) -> bytes:
    n = int(seconds * rate)
    t = np.arange(n) / rate
    sig = np.sin(2 * math.pi * freq * t)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels), w.setsampwidth(width), w.setframerate(rate)
        if width == 1:
            frames = (sig * 100 + 128).astype(np.uint8)
        elif width == 2:
            frames = (sig * 12000).astype("<i2")
        elif width == 3:
            v = (sig * 3_000_000).astype(np.int32)
            frames = np.frombuffer(b"".join(struct.pack("<i", int(x))[:3] for x in v), dtype=np.uint8)
        else:
            frames = (sig * 800_000_000).astype("<i4")
        data = np.repeat(frames, channels) if channels > 1 else frames
        w.writeframes(data.tobytes())
    return buf.getvalue()


def dominant_hz(pcm: bytes, rate: int) -> float:
    x = np.frombuffer(pcm, dtype="<i2").astype(np.float64)
    spec = np.abs(np.fft.rfft(x * np.hanning(x.size)))
    return float(np.argmax(spec) * rate / x.size)


# ---------------------------------------------------------------- audio conversion (what the avatar worker requires: 16 kHz mono PCM16)
def test_16k_mono_wav_passes_through_unchanged_in_length():
    pcm, rate = pcm_mod.wav_to_pcm16_mono(wav_bytes(1.0, 16000))
    assert rate == 16000 and len(pcm) == 32000 and abs(dominant_hz(pcm, 16000) - 440) < 5


@pytest.mark.parametrize("rate,channels,width", [(24000, 1, 2), (22050, 2, 2), (44100, 2, 2), (8000, 1, 2), (48000, 1, 4), (16000, 1, 1), (16000, 1, 3)])
def test_any_wav_becomes_16k_mono_pcm16_with_the_same_pitch(rate, channels, width):
    pcm, src = pcm_mod.wav_to_pcm16_mono(wav_bytes(1.0, rate, channels, width))
    assert src == rate
    assert abs(len(pcm) // 2 - 16000) <= 2, "one second in must be one second out"
    assert abs(dominant_hz(pcm, 16000) - 440) < 10, "resampling must not change the pitch"
    peak = np.abs(np.frombuffer(pcm, dtype="<i2")).max()
    assert peak > 1500, "audio must not be silenced by the conversion"


def test_unreadable_audio_is_refused_with_a_safe_message():
    with pytest.raises(pcm_mod.AudioFormatError):
        pcm_mod.wav_to_pcm16_mono(b"not a wav file at all")
    with pytest.raises(pcm_mod.AudioFormatError):
        pcm_mod.wav_to_pcm16_mono(b"")


def test_duration_helper():
    assert pcm_mod.duration_s(b"\x00\x00" * 8000) == 0.5


# ---------------------------------------------------------------- tokens: the shape that makes the worker start
@needs_livekit
def test_avatar_worker_token_is_an_agent_that_publishes_on_behalf_of_our_agent():
    tok = lkint.make_token("r1", svc.AVATAR_IDENTITY, "Assistant", role="assistant", kind="agent",
                           attributes={svc.ATTR_PUBLISH_ON_BEHALF: svc.AGENT_IDENTITY})
    c = jwt.decode(tok, S.livekit_api_secret, algorithms=["HS256"])
    assert c["kind"] == "agent" and c["attributes"]["lk.publish_on_behalf"] == "resolveiq-agent"
    assert c["video"]["room"] == "r1" and c["video"]["canPublish"] is True and not c["video"].get("roomAdmin")


@needs_livekit
def test_student_viewer_token_can_watch_but_not_publish_or_send_data():
    c = jwt.decode(lkint.make_token("r1", "student:x", "S", role="student", can_publish=False, can_publish_data=False), S.livekit_api_secret,
                   algorithms=["HS256"])
    assert c["video"]["canSubscribe"] is True and not c["video"].get("canPublish") and not c["video"].get("canPublishData")
    assert "kind" not in c or c["kind"] != "agent"


@needs_livekit
def test_ordinary_tokens_are_unchanged_by_the_new_options():
    c = jwt.decode(lkint.make_token("r1", "student:x", "S", role="student"), S.livekit_api_secret, algorithms=["HS256"])
    assert c["video"]["canPublish"] is True and c["video"]["canPublishData"] is True and "attributes" not in c


# ---------------------------------------------------------------- safety net: billed sessions are always bounded
class FakeRtc:
    def __init__(self, state, remote):
        self.connection_state, self.remote_participants = state, remote


def avatar_room(state=None, remote=None, **kw):
    from livekit import rtc
    r = svc.AvatarRoom("resolveiq-avatar-test", kw.pop("user_id", uuid.uuid4()), "student:u", "wss://x")
    r.rtc = FakeRtc(rtc.ConnectionState.CONN_CONNECTED if state is None else state, remote if remote is not None else {})
    for k, v in kw.items():
        setattr(r, k, v)
    return r


def participant_with_video():
    from livekit import rtc
    pub = types.SimpleNamespace(kind=rtc.TrackKind.KIND_VIDEO)
    return types.SimpleNamespace(track_publications={"t": pub})


def test_watchdog_ends_a_session_after_the_maximum_duration():
    r = avatar_room(remote={"student:u": object(), svc.AVATAR_IDENTITY: participant_with_video()})
    assert r.verdict(r.created + 5, 600) is None
    assert r.verdict(r.created + 601, 600) == "max_duration"


def test_watchdog_ends_a_session_when_the_student_leaves():
    r = avatar_room(remote={"student:u": object(), svc.AVATAR_IDENTITY: participant_with_video()})
    r.avatar_ready_once = True
    assert r.verdict(r.created + 1, 600) is None and r.student_seen
    r.rtc.remote_participants.pop("student:u")
    assert r.verdict(r.created + 10, 600) is None, "a brief reconnect must not end the session"
    assert r.verdict(r.created + 40, 600) == "student_left"


def test_watchdog_ends_a_session_nobody_ever_joined():
    r = avatar_room(remote={svc.AVATAR_IDENTITY: participant_with_video()})
    r.avatar_ready_once = True
    assert r.verdict(r.created + 30, 600) is None
    assert r.verdict(r.created + 100, 600) == "student_never_joined"


def test_watchdog_ends_a_session_when_the_avatar_disappears_or_our_connection_dies():
    from livekit import rtc
    r = avatar_room(remote={"student:u": object()})
    r.avatar_ready_once = True
    assert r.verdict(r.created + 1, 600) is None
    assert r.verdict(r.created + 20, 600) == "avatar_left"
    d = avatar_room(state=rtc.ConnectionState.CONN_DISCONNECTED, remote={"student:u": object(), svc.AVATAR_IDENTITY: participant_with_video()})
    assert d.verdict(d.created + 1, 600) is None and d.verdict(d.created + 20, 600) == "agent_disconnected"


def test_only_the_avatar_worker_may_report_playback():
    r = avatar_room()
    ok = types.SimpleNamespace(caller_identity=svc.AVATAR_IDENTITY, payload=json.dumps({"playback_position": 1.5, "interrupted": True}))
    evil = types.SimpleNamespace(caller_identity="student:u", payload="{}")
    r.segments_sent = 1
    assert r._on_finished(evil) == "reject" and r.segments_finished == 0
    assert r._on_finished(ok) == "ok" and r.segments_finished == 1 and r.last_finished["interrupted"] is True and not r.speaking()
    assert r._on_started(evil) == "reject" and r._on_started(types.SimpleNamespace(caller_identity=svc.AVATAR_IDENTITY, payload="")) == "ok"


@pytest.fixture()
def clean_registry():
    with svc._rooms_lock:
        svc._rooms.clear(), svc._starting.clear()
    yield
    with svc._rooms_lock:
        svc._rooms.clear(), svc._starting.clear()


def test_slots_are_reserved_before_anything_billable_starts(monkeypatch, clean_registry):
    monkeypatch.setattr(svc.bey, "configured", lambda: True)
    monkeypatch.setattr(S, "livekit_url", "wss://example.invalid", raising=False)
    monkeypatch.setattr(S, "avatar_max_sessions", 2, raising=False)
    gate, started = threading.Event(), []

    def slow(user_id, name, s):
        started.append(user_id)
        gate.wait(5)
        return {"session_id": "x"}
    monkeypatch.setattr(svc, "_start_reserved", slow)
    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    results = {}

    def go(key, uid):
        try:
            results[key] = svc.start(uid, "n")
        except svc.AvatarUnavailable as e:
            results[key] = str(e)
    t = [threading.Thread(target=go, args=(k, u)) for k, u in (("a", a), ("b", b))]
    [x.start() for x in t]
    for _ in range(100):
        if len(started) == 2:
            break
        threading.Event().wait(0.02)
    assert len(started) == 2
    go("a2", a)                                    # the same student again while the first is still starting
    go("c", c)                                     # a third student while two slots are taken
    gate.set()
    [x.join(5) for x in t]
    assert "already starting" in results["a2"] and "busy" in results["c"]
    assert results["a"] == {"session_id": "x"} and results["b"] == {"session_id": "x"}
    assert not svc._starting, "slots must be released afterwards"


def test_start_refuses_cleanly_when_not_configured(monkeypatch, clean_registry):
    monkeypatch.setattr(svc.bey, "configured", lambda: False)
    with pytest.raises(svc.AvatarUnavailable):
        svc.start(uuid.uuid4(), "n")


def test_ending_an_unknown_session_still_tells_the_provider(monkeypatch, clean_registry):
    ended = []
    monkeypatch.setattr(svc.bey, "end_session", lambda sid: ended.append(sid))
    assert svc.end("sess-from-before-a-restart") is False and ended == ["sess-from-before-a-restart"]


# ---------------------------------------------------------------- HTTP surface
@pytest.fixture(autouse=True)
def _reset():
    limiter.reset()


def login(client):
    r = client.post(f"{API}/auth/login", json={"email": "student1@demo.example.com", "password": S.seed_student_password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}, r.json()


def test_avatar_endpoints_require_a_student_session(client):
    for method, path in (("post", "/voice/avatar/session"), ("post", "/voice/avatar/session/x/speak"), ("post", "/voice/avatar/session/x/interrupt"),
                         ("get", "/voice/avatar/session/x"), ("post", "/voice/avatar/session/x/end")):
        assert getattr(client, method)(API + path, **({"json": {"text": "hi"}} if path.endswith("speak") else {})).status_code == 401, path


def test_speak_validates_input_and_hides_other_students_sessions(client, clean_registry):
    h, _ = login(client)
    assert client.post(f"{API}/voice/avatar/session/none/speak", json={"text": "hi"}, headers=h).status_code == 404
    assert client.post(f"{API}/voice/avatar/session/none/speak", json={"text": ""}, headers=h).status_code == 422
    assert client.post(f"{API}/voice/avatar/session/none/speak", json={"text": "x" * 901}, headers=h).status_code == 422
    assert client.post(f"{API}/voice/avatar/session/none/speak", json={"text": "hi", "language": "fr"}, headers=h).status_code == 422
    foreign = avatar_room(user_id=uuid.uuid4())
    foreign.session_id = "someone-elses-session"
    with svc._rooms_lock:
        svc._rooms[foreign.session_id] = foreign
    for method, path in (("post", "/speak"), ("post", "/interrupt"), ("get", ""), ("post", "/end")):
        r = getattr(client, method)(f"{API}/voice/avatar/session/someone-elses-session{path}", headers=h,
                                    **({"json": {"text": "hi"}} if path == "/speak" else {}))
        assert r.status_code == 404, (path, r.status_code)
    assert "someone-elses-session" in svc._rooms, "another student's session must not be ended by this student"
