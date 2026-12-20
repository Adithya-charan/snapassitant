"""Signed, short-lived media tokens so the video file is only streamed to an authorised playback request."""
from __future__ import annotations

import functools
import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt

from app.config import get_settings

ASSET = Path(__file__).resolve().parents[2] / "assets" / "demo-lesson.mp4"


def sign(lesson_id: str, user_id: uuid.UUID, minutes: int = 30) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": str(user_id), "lesson": lesson_id, "typ": "media", "exp": now + timedelta(minutes=minutes)},
                      get_settings().jwt_secret, algorithm="HS256")


def verify(token: str, lesson_id: str) -> bool:
    try:
        d = jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        return False
    return d.get("typ") == "media" and d.get("lesson") == lesson_id


def asset_for(lesson_id: str) -> Path:
    """The ONE place that decides which video file a lesson streams. Today every lesson maps to the single generated demo clip
    (there are no per-lesson video assets); a real catalogue would map lesson ids to their own files here."""
    return ASSET


def is_demo(lesson_id: str) -> bool:
    return asset_for(lesson_id) == ASSET


@functools.lru_cache(maxsize=8)
def _sha256(path: str, mtime_ns: int, size: int) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def describe(path: Path) -> dict:
    """Existence, size and content fingerprint of a media file (cached per modification time)."""
    try:
        st = path.stat()
    except OSError:
        return {"exists": False, "size_bytes": 0, "sha256": None}
    return {"exists": True, "size_bytes": st.st_size, "sha256": _sha256(str(path), st.st_mtime_ns, st.st_size)}
