"""RESEARCH PROBE (not product code): does the Beyond Presence avatar worker publish video when the room is shaped the way LiveKit's avatar
protocol documents (docs.livekit.io/agents/models/avatar: worker = participant of kind 'agent' carrying attribute lk.publish_on_behalf=<agent identity>,
and an agent participant present in the room)?  Compare with probe_avatar.py, which mirrors what the product does today.
Costs ~30 s of Beyond Presence session time. Prints no keys/tokens."""
import asyncio
import sys
import time
import uuid
from datetime import timedelta
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import httpx  # noqa: E402
from livekit import api, rtc  # noqa: E402

import probe_avatar  # noqa: E402
from app.config import get_settings  # noqa: E402

S = get_settings()
URL = S.livekit_url


def token(room: str, identity: str, *, kind: str | None = None, attrs: dict | None = None, publish=True) -> str:
    t = api.AccessToken(S.livekit_api_key, S.livekit_api_secret).with_identity(identity).with_name(identity).with_ttl(timedelta(minutes=10))
    t = t.with_grants(api.VideoGrants(room_join=True, room=room, can_publish=publish, can_subscribe=True, can_publish_data=True))
    if kind:
        t = t.with_kind(kind)
    if attrs:
        t = t.with_attributes(attrs)
    return t.to_jwt()


async def run() -> None:
    room = f"audit-avatar-{uuid.uuid4().hex[:8]}"
    lkapi = api.LiveKitAPI(URL.replace("wss://", "https://"), S.livekit_api_key, S.livekit_api_secret)
    await lkapi.room.create_room(api.CreateRoomRequest(name=room, empty_timeout=120, max_participants=4))
    agent_room = rtc.Room()
    sid = None
    try:
        await agent_room.connect(URL, token(room, "resolveiq-agent", kind="agent"))
        print("agent participant (kind=agent) joined the room", flush=True)
        t0 = time.perf_counter()
        r = httpx.post("https://api.bey.dev/v1/sessions", headers={"x-api-key": S.bey_api_key}, timeout=60,
                       json={"avatar_id": S.bey_avatar_id, "url": URL, "transport": "livekit",
                             "token": token(room, "bey-avatar-agent", kind="agent", attrs={"lk.publish_on_behalf": "resolveiq-agent"}, publish=True)})
        print(f"POST /v1/sessions (documented avatar-worker token) -> {r.status_code} in {int((time.perf_counter() - t0) * 1000)} ms", flush=True)
        if r.status_code >= 300:
            print(r.text[:200]); return
        sid = r.json().get("id")
        res = await probe_avatar.observe(URL, token(room, "student:probe"))
        print("\n--- room events as seen by the student ---")
        print("\n".join(res["events"]))
        print("\nremote participants:", res["remote"])
        print(f"video frames: {res['video_frames']} (size {res['video_size']}, first at {res['first_video_at']}) | audio frames: {res['audio_frames']} (peak {res['audio_peak']})")
    finally:
        if sid:
            e = httpx.post(f"https://api.bey.dev/v1/sessions/{sid}/end", headers={"x-api-key": S.bey_api_key}, timeout=30)
            print("end session ->", e.status_code, flush=True)
        await agent_room.disconnect()
        await lkapi.room.delete_room(api.DeleteRoomRequest(room=room))
        await lkapi.aclose()


asyncio.run(run())
