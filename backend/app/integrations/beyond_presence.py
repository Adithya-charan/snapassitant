"""Beyond Presence avatar (optional). Modular: if unconfigured or failing, the product runs voice-only.
API per docs.bey.dev: POST /v1/sessions {avatar_id,url,token}; POST /v1/sessions/{id}/end. Auth header: x-api-key."""
from __future__ import annotations

import httpx

from app.config import get_settings

BASE = "https://api.bey.dev"


class AvatarError(RuntimeError):
    pass


def configured() -> bool:
    s = get_settings()
    return bool(s.bey_api_key and s.bey_avatar_id)


def _h() -> dict:
    return {"x-api-key": get_settings().bey_api_key, "Content-Type": "application/json"}


def start_session(livekit_url: str, livekit_token: str) -> dict:
    if not configured():
        raise AvatarError("Avatar is not configured.")
    try:
        r = httpx.post(f"{BASE}/v1/sessions", headers=_h(), timeout=30,
                       json={"avatar_id": get_settings().bey_avatar_id, "url": livekit_url, "token": livekit_token, "transport": "livekit"})
    except httpx.HTTPError as e:
        raise AvatarError("Avatar service is unreachable.") from e
    if r.status_code == 402:
        raise AvatarError("Avatar usage limit reached on the current plan.")
    if r.status_code == 429:
        raise AvatarError("Avatar concurrency limit reached.")
    if r.status_code in (401, 403):
        raise AvatarError("Avatar service rejected the server credentials.")
    if r.status_code >= 300:
        raise AvatarError(f"Avatar service error ({r.status_code}).")
    return r.json()


def end_session(session_id: str) -> None:
    try:
        httpx.post(f"{BASE}/v1/sessions/{session_id}/end", headers=_h(), timeout=15)
    except httpx.HTTPError:
        pass  # best effort; the avatar leaves when the room closes
