"""Sentry (backend). Active only when SENTRY_DSN is set; otherwise a no-op. Not verified against a real Sentry project."""
from __future__ import annotations

from app.config import get_settings
from app.monitoring.sanitize import mask


def init() -> bool:
    dsn = get_settings().sentry_dsn
    if not dsn:
        return False
    import sentry_sdk

    def scrub(event, _hint):
        for ex in (event.get("exception") or {}).get("values", []):
            if ex.get("value"):
                ex["value"] = mask(ex["value"], 300)
        event.pop("request", None)           # no headers, cookies or bodies
        event.pop("user", None)
        return event

    sentry_sdk.init(dsn=dsn, send_default_pii=False, traces_sample_rate=0.0, before_send=scrub)
    return True
