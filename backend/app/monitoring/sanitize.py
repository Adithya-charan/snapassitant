"""Data minimisation for everything that enters telemetry, incident evidence, LLM prompts or logs.

Rules: no cookies/tokens/passwords/keystrokes ever; URLs lose query strings and fragments; e-mail addresses, phone
numbers and token-like strings are masked; every string is length-capped; unknown payload keys are dropped."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
JWT = re.compile(r"eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{4,}")
BEARER = re.compile(r"(?i)\b(bearer|token|authorization|api[_-]?key|secret|password|passwd|cookie)\b\s*[:=]?\s*\S+")
LONG_SECRET = re.compile(r"\b[A-Za-z0-9_\-]{32,}\b")
PHONE = re.compile(r"(?<!\d)(?:\+?\d[\s-]?){10,13}(?!\d)")
UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")

FEATURES = {"home", "courses", "course", "lesson", "roadmaps", "compiler", "mock-interview", "interview-prep",
            "mock-test", "resume", "snappie", "events", "jobs", "community", "profile", "login", "support", "other"}


def mask(text: object, limit: int = 300) -> str:
    s = str(text if text is not None else "")
    s = JWT.sub("[token]", s)
    s = BEARER.sub(lambda m: m.group(1) + "=[redacted]", s)
    s = EMAIL.sub("[email]", s)
    s = LONG_SECRET.sub("[redacted]", s)
    s = PHONE.sub("[phone]", s)
    return s[:limit]


def clean_path(url: object) -> str:
    """Path only: no host, query or fragment; ids collapsed so the same endpoint groups together."""
    try:
        path = urlsplit(str(url or "")).path or "/"
    except ValueError:
        path = "/"
    path = re.sub(r"^/api/v1", "", path)
    path = UUID.sub(":id", path)
    path = re.sub(r"/\d+(?=/|$)", "/:n", path)
    return path[:160]


PLAYBACK_STATES = {"idle", "loading", "playing", "paused", "buffering", "error", "ended", "blocked"}


def clean_facts(f: object) -> dict | None:
    """What the page itself reports about its state (e.g. the lesson player). Whitelisted keys only, each length-capped and masked;
    the stream URL loses its signed token. These are *reported* facts: the server never treats them as verified."""
    if not isinstance(f, dict):
        return None
    out: dict = {}
    for k, n in (("course", 64), ("lesson", 64), ("lesson_title", 120), ("api_code", 48)):
        if f.get(k):
            out[k] = mask(f[k], n)
    if f.get("stream_path"):
        out["stream_path"] = clean_path(f["stream_path"])
    if f.get("playback_state") in PLAYBACK_STATES:
        out["playback_state"] = f["playback_state"]
    for k in ("ready_state", "network_state", "error_code", "position_s", "duration_s", "api_status"):
        try:
            if f.get(k) is not None:
                out[k] = int(f[k])
        except (TypeError, ValueError):
            pass
    for k in ("demo_video", "paused"):
        if f.get(k) is not None:
            out[k] = bool(f[k])
    return out or None


def clean_page_context(ctx: dict | None) -> dict | None:
    if not isinstance(ctx, dict):
        return None
    feature = str(ctx.get("feature", "other"))
    out = {"feature": feature if feature in FEATURES else "other", "path": clean_path(ctx.get("path", "/"))}
    if ctx.get("label"):
        out["label"] = mask(ctx["label"], 80)
    facts = clean_facts(ctx.get("facts"))
    if facts:
        out["facts"] = facts
    return out


# kind -> {allowed key: type}. Anything else is dropped.
SCHEMA: dict[str, dict[str, type]] = {
    "page_view": {"path": str, "feature": str, "load_ms": int},
    "api_request": {"method": str, "path": str, "status": int, "duration_ms": int, "network_error": bool, "timeout": bool, "code": str},
    "js_error": {"message": str, "source": str, "line": int},
    "unhandled_rejection": {"message": str},
    "console_error": {"message": str},
    "video_state": {"state": str, "course": str, "lesson": str, "wait_ms": int, "error_code": int, "ready_state": int, "network_state": int},
    "submission_state": {"test": str, "attempt": str, "state": str, "wait_ms": int},
    "job_state": {"job": str, "id": str, "state": str, "wait_ms": int},
    "ai_feature": {"feature": str, "state": str, "wait_ms": int, "model": str},
    "mic_error": {"name": str},
    "mic_ok": {},
    "backend_request": {"method": str, "path": str, "status": int, "duration_ms": int},
    "backend_exception": {"path": str, "type": str, "message": str},
    "state_check": {"check": str, "target": str, "state": str, "age_s": int, "detail": str},
}
KINDS = set(SCHEMA)


def clean_payload(kind: str, payload: dict | None) -> dict:
    allowed = SCHEMA.get(kind, {})
    out: dict = {}
    for k, typ in allowed.items():
        v = (payload or {}).get(k)
        if v is None:
            continue
        if typ is str:
            out[k] = clean_path(v) if k == "path" else mask(v)
        elif typ is bool:
            out[k] = bool(v)
        elif typ is int:
            try:
                out[k] = int(v)
            except (TypeError, ValueError):
                pass
    return out
