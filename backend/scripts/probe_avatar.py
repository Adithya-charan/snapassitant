"""Real Beyond Presence + LiveKit probe. What does the avatar worker actually do in the room that POST /voice/avatar/session creates?

Uses the backend's own endpoint as a throw-away student, joins the returned room with the returned student token through the LiveKit rtc SDK,
and records every participant/track event with timestamps plus video/audio frame counts. Costs ~25 s of Beyond Presence session time.
Prints no keys or tokens.   Run: backend/.venv/Scripts/python.exe backend/scripts/probe_avatar.py   (backend on :8000)"""
import array
import asyncio
import math
import sys
import time
import uuid
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
from livekit import rtc  # noqa: E402
from sqlalchemy import delete  # noqa: E402

from app.db.models import User  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402

API = "http://localhost:8000/api/v1"
OBSERVE_S = 20


async def observe(url: str, token: str) -> dict:
    room = rtc.Room()
    t0 = time.perf_counter()
    ts = lambda: f"{time.perf_counter() - t0:5.2f}s"  # noqa: E731
    events: list[str] = []
    st = {"video_frames": 0, "audio_frames": 0, "audio_peak": 0, "video_size": None, "first_video_at": None, "first_audio_at": None}
    tasks: list[asyncio.Task] = []

    @room.on("participant_connected")
    def _pc(p: rtc.RemoteParticipant):
        events.append(f"{ts()} participant joined: identity={p.identity!r} kind={rtc.ParticipantKind.Name(p.kind)} attributes={dict(p.attributes)}")

    @room.on("track_published")
    def _tp(pub: rtc.RemoteTrackPublication, p: rtc.RemoteParticipant):
        events.append(f"{ts()} track published by {p.identity!r}: kind={rtc.TrackKind.Name(pub.kind)} source={rtc.TrackSource.Name(pub.source)}")

    @room.on("track_subscribed")
    def _ts(track: rtc.Track, pub: rtc.RemoteTrackPublication, p: rtc.RemoteParticipant):
        events.append(f"{ts()} subscribed to {rtc.TrackKind.Name(track.kind)} track from {p.identity!r}")
        if track.kind == rtc.TrackKind.KIND_VIDEO:
            async def vid():
                async for ev in rtc.VideoStream(track):
                    st["video_frames"] += 1
                    st["video_size"] = (ev.frame.width, ev.frame.height)
                    st["first_video_at"] = st["first_video_at"] or ts()
            tasks.append(asyncio.create_task(vid()))
        elif track.kind == rtc.TrackKind.KIND_AUDIO:
            async def aud():
                async for ev in rtc.AudioStream(track):
                    st["audio_frames"] += 1
                    st["first_audio_at"] = st["first_audio_at"] or ts()
                    s = array.array("h"); s.frombytes(bytes(ev.frame.data))
                    st["audio_peak"] = max(st["audio_peak"], max((abs(x) for x in s), default=0))
            tasks.append(asyncio.create_task(aud()))

    @room.on("disconnected")
    def _d(reason):
        events.append(f"{ts()} disconnected from room")

    await room.connect(url, token)
    events.append(f"{ts()} student connected; participants already present: {[p.identity for p in room.remote_participants.values()]}")
    await asyncio.sleep(OBSERVE_S)
    summary = {"events": events, **st, "remote": [(p.identity, rtc.ParticipantKind.Name(p.kind), dict(p.attributes),
                                                     [(rtc.TrackKind.Name(t.kind), rtc.TrackSource.Name(t.source)) for t in p.track_publications.values()])
                                                    for p in room.remote_participants.values()]}
    await room.disconnect()
    for t in tasks:
        t.cancel()
    return summary


def main() -> int:
    email = f"avatar-{uuid.uuid4().hex[:6]}@example.com"
    r = httpx.post(f"{API}/auth/register", json={"email": email, "name": "Avatar Probe", "password": "password123"}, timeout=30)
    assert r.status_code == 201, r.text
    uid = uuid.UUID(r.json()["user"]["id"])
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    sess = None
    try:
        t0 = time.perf_counter()
        resp = httpx.post(f"{API}/voice/avatar/session", headers=h, timeout=60)
        print(f"POST /voice/avatar/session -> {resp.status_code} in {int((time.perf_counter() - t0) * 1000)} ms", flush=True)
        if resp.status_code != 200:
            print("body:", resp.text[:300]); return 1
        sess = resp.json()
        print("room prefix ok:", sess["room"].startswith("resolveiq-avatar-"), "| session id present:", bool(sess["session_id"]), "| wss:", sess["url"].startswith("wss://"), flush=True)
        res = asyncio.run(observe(sess["url"], sess["token"]))
        print(f"\n--- what happened in the room during {OBSERVE_S}s (no audio was sent to the avatar by anyone) ---")
        print("\n".join(res["events"]))
        print("\nremote participants at the end:", res["remote"])
        print(f"video frames received: {res['video_frames']} (size {res['video_size']}, first at {res['first_video_at']})")
        print(f"audio frames received: {res['audio_frames']} (peak amplitude {res['audio_peak']}, first at {res['first_audio_at']})")
        return 0
    finally:
        if sess:
            e = httpx.post(f"{API}/voice/avatar/session/{sess['session_id']}/end", params={"room": sess["room"]}, headers=h, timeout=30)
            print(f"POST .../end -> {e.status_code}", flush=True)
        with SessionLocal() as db:
            db.execute(delete(User).where(User.id == uid))
            db.commit()


if __name__ == "__main__":
    sys.exit(main())
