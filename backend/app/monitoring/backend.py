"""Backend-side monitoring: record server failures as telemetry (with the trace id), and run the state sweeper."""
from __future__ import annotations

import asyncio
import logging
import time

import anyio
import jwt
from fastapi import Request

from app.config import get_settings
from app.db.models import TelemetryEvent
from app.db.session import SessionLocal
from app.monitoring import detector, otel
from app.monitoring.sanitize import clean_path, mask

log = logging.getLogger(__name__)
SKIP = ("/api/v1/telemetry", "/api/v1/health")


def _user_id(request: Request):
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        return None
    try:
        import uuid
        return uuid.UUID(jwt.decode(auth[7:], get_settings().jwt_secret, algorithms=["HS256"])["sub"])
    except Exception:  # noqa: BLE001
        return None


def _store(user_id, path: str, method: str, status: int, ms: int, trace: str | None, exc: str | None) -> None:
    with SessionLocal() as db:
        db.add(TelemetryEvent(user_id=user_id, session_id="backend", mode="production", source="backend",
                              kind="backend_exception" if exc else "backend_request", severity="error",
                              payload={"method": method, "path": clean_path(path), "status": status, "duration_ms": ms} if not exc else
                              {"path": clean_path(path), "type": exc, "message": f"HTTP {status}"}, trace_id=trace))
        db.commit()


async def record_backend_requests(request: Request, call_next):
    """Only failures (5xx / unhandled exceptions) are stored: cheap, and exactly what correlation needs."""
    if request.url.path.startswith(SKIP) or not request.url.path.startswith("/api/"):
        return await call_next(request)
    t0 = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception as e:  # noqa: BLE001
        await anyio.to_thread.run_sync(_store, _user_id(request), request.url.path, request.method, 500, int((time.perf_counter() - t0) * 1000),
                                       otel.current_trace_id(), type(e).__name__)
        raise
    if response.status_code >= 500:
        await anyio.to_thread.run_sync(_store, _user_id(request), request.url.path, request.method, response.status_code,
                                       int((time.perf_counter() - t0) * 1000), otel.current_trace_id(), None)
    return response


def sweep_once(mode: str = "production") -> int:
    with SessionLocal() as db:
        found = detector.sweep(db, mode)
        db.commit()
        return len(found)


async def sweeper_loop(interval: int = 30) -> None:
    while True:
        try:
            await anyio.to_thread.run_sync(sweep_once)
        except Exception:  # noqa: BLE001
            log.exception("sweeper failed")
        await asyncio.sleep(interval)
