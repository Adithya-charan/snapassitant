"""LiveKit: room lifecycle + short-lived, identity-bound access tokens. Secrets stay server-side."""
from __future__ import annotations

import asyncio
from datetime import timedelta

from livekit import api as lk

from app.config import get_settings


class LiveKitNotConfigured(RuntimeError):
    pass


def _cfg():
    s = get_settings()
    if not (s.livekit_url and s.livekit_api_key and s.livekit_api_secret):
        raise LiveKitNotConfigured("LiveKit credentials are not configured")
    return s


def ws_url() -> str:
    return _cfg().livekit_url


def room_name(call_id) -> str:
    return f"resolveiq-{call_id}"


def make_token(room: str, identity: str, name: str, *, role: str, ttl_minutes: int = 10, kind: str | None = None,
               attributes: dict[str, str] | None = None, can_publish: bool = True, can_publish_data: bool = True) -> str:
    """`kind="agent"` and `attributes` are what the Beyond Presence avatar protocol needs (see app/avatar/service.py)."""
    s = _cfg()
    grants = lk.VideoGrants(room_join=True, room=room, can_publish=can_publish, can_subscribe=True, can_publish_data=can_publish_data,
                            room_admin=(role == "agent"))
    tok = (lk.AccessToken(s.livekit_api_key, s.livekit_api_secret).with_identity(identity).with_name(name)
           .with_grants(grants).with_ttl(timedelta(minutes=ttl_minutes)).with_metadata(f'{{"role":"{role}"}}'))
    if kind:
        tok = tok.with_kind(kind)
    if attributes:
        tok = tok.with_attributes(attributes)
    return tok.to_jwt()


async def _with_api(fn):
    s = _cfg()
    http = s.livekit_url.replace("wss://", "https://").replace("ws://", "http://")
    client = lk.LiveKitAPI(http, s.livekit_api_key, s.livekit_api_secret)
    try:
        return await fn(client)
    finally:
        await client.aclose()


def create_room(name: str, max_participants: int = 2, empty_timeout: int = 300) -> None:
    async def go(c):
        await c.room.create_room(lk.CreateRoomRequest(name=name, empty_timeout=empty_timeout, max_participants=max_participants))
    asyncio.run(_with_api(go))


def delete_room(name: str) -> None:
    async def go(c):
        await c.room.delete_room(lk.DeleteRoomRequest(room=name))
    asyncio.run(_with_api(go))


def list_participants(name: str) -> list[str]:
    async def go(c):
        res = await c.room.list_participants(lk.ListParticipantsRequest(room=name))
        return [p.identity for p in res.participants]
    return asyncio.run(_with_api(go))


def verify_webhook(body: str, auth_header: str):
    s = _cfg()
    return lk.WebhookReceiver(lk.TokenVerifier(s.livekit_api_key, s.livekit_api_secret)).receive(body, auth_header)
