import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, VerifyMismatchError

from app.config import get_settings

_ph = PasswordHasher()
ALGO = "HS256"


def hash_password(password: str) -> str:
    return _ph.hash(password)


class PasswordCheckBusy(RuntimeError):
    """Argon2 could not allocate memory (host under pressure). Not a wrong password."""


# Each verification needs ~64 MiB; bounding concurrency keeps a login burst from exhausting memory.
_slots = threading.BoundedSemaphore(2)


def verify_password(password: str, hashed: str) -> bool:
    with _slots:
        for attempt in (1, 2):
            try:
                return _ph.verify(hashed, password)
            except VerifyMismatchError:
                return False
            except VerificationError as e:       # e.g. "Memory allocation error": transient, retry once
                if attempt == 2:
                    raise PasswordCheckBusy(str(e)) from e
                time.sleep(0.3)
    return False


def _encode(sub: str, role: str, kind: str, delta: timedelta, scope: str | None = None) -> str:
    now = datetime.now(timezone.utc)
    payload = {"sub": sub, "role": role, "typ": kind, "iat": now, "exp": now + delta, "jti": uuid.uuid4().hex}
    if scope:
        payload["scope"] = scope      # "diag": read-only, short-lived session used by the Browser Agent
    return jwt.encode(payload, get_settings().jwt_secret, algorithm=ALGO)


def create_access_token(user_id: uuid.UUID, role: str, scope: str | None = None) -> str:
    minutes = min(5, get_settings().access_token_minutes) if scope else get_settings().access_token_minutes
    return _encode(str(user_id), role, "access", timedelta(minutes=minutes), scope)


def create_diag_refresh_token(user_id: uuid.UUID, role: str, minutes: int) -> str:
    """Short-lived, read-only session for the Browser Agent. Never shown to an LLM or returned to a client."""
    return _encode(str(user_id), role, "refresh", timedelta(minutes=minutes), "diag")


def create_refresh_token(user_id: uuid.UUID, role: str) -> str:
    return _encode(str(user_id), role, "refresh", timedelta(days=get_settings().refresh_token_days))


def decode_token(token: str, expected_type: str) -> dict:
    data = jwt.decode(token, get_settings().jwt_secret, algorithms=[ALGO])
    if data.get("typ") != expected_type:
        raise jwt.InvalidTokenError("wrong token type")
    return data
