"""Telemetry ingestion: validate, minimise, store, then run the detector."""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.db.models import Incident, TelemetryEvent, User
from app.monitoring import detector
from app.monitoring.sanitize import KINDS, clean_page_context, clean_path, clean_payload, mask

log = logging.getLogger(__name__)
MAX_BATCH = 50


def ingest(db: Session, user: User, session_id: str, events: list[dict], *, mode: str = "production", source: str = "frontend") -> dict:
    if mode == "production" and not user.diagnostics_consent:
        return {"accepted": 0, "dropped": len(events), "reason": "no_consent", "incidents": []}
    accepted, touched, stored = 0, {}, []
    for raw in events[:MAX_BATCH]:
        kind = str(raw.get("kind", ""))
        if kind not in KINDS:
            continue
        page = clean_path(raw.get("page")) if raw.get("page") else None
        trace = str(raw.get("trace_id") or "")[:32]
        trace = trace if len(trace) == 32 and all(c in "0123456789abcdef" for c in trace) else None
        ev = TelemetryEvent(user_id=user.id, session_id=mask(session_id, 64), mode=mode, source=source, kind=kind,
                            severity=str(raw.get("severity", "info"))[:10] if raw.get("severity") in ("info", "warning", "error") else "info",
                            page=page, activity=mask(raw.get("activity"), 64) if raw.get("activity") else None,
                            payload=clean_payload(kind, raw.get("payload")), trace_id=trace, occurred_at=datetime.now(timezone.utc))
        db.add(ev)
        db.flush()
        accepted += 1
        stored.append(ev)
        try:
            inc = detector.on_event(db, ev)
            if inc is not None:
                touched[inc.id] = inc
        except Exception:  # noqa: BLE001 - detection must never break telemetry intake
            log.exception("detector failed for event %s", kind)
    try:
        from app.agents.supervisor import apply_signals
        apply_signals(db, user, stored, mode)    # a later success can verify an earlier fix
    except Exception:  # noqa: BLE001
        log.exception("signal handling failed")
    db.commit()
    return {"accepted": accepted, "dropped": max(0, len(events) - accepted), "incidents": [str(i) for i in touched]}
