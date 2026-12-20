"""Outbound webhooks to n8n. n8n only notifies/automates; it never owns AI answers or conversation state.
Failures are recorded and never block the support flow."""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os

import httpx
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import WebhookDelivery

log = logging.getLogger("resolveiq.n8n")


def sign(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def notify(db: Session, event: str, payload: dict) -> str:
    """Returns delivery status: sent | failed | skipped_not_configured."""
    s = get_settings()
    row = WebhookDelivery(target="n8n", event=event, payload=payload, status="pending")
    db.add(row)
    if not s.n8n_webhook_base:
        row.status = "skipped_not_configured"
        db.flush()
        return row.status
    body = json.dumps({"event": event, "data": payload}, default=str).encode()
    headers = {"Content-Type": "application/json", "X-ResolveIQ-Event": event}
    secret = s.n8n_hmac_secret
    if secret:
        headers["X-ResolveIQ-Signature"] = sign(body, secret)
    try:
        r = httpx.post(f"{s.n8n_webhook_base.rstrip('/')}/{event.replace('.', '-')}", content=body, headers=headers, timeout=5)
        row.status = "sent" if r.status_code < 300 else "failed"
        row.attempts = 1
    except httpx.HTTPError as e:
        log.warning("n8n delivery failed: %s", e)
        row.status, row.attempts = "failed", 1
    db.flush()
    return row.status
