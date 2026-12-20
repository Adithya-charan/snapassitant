"""Human voice calls: REST (authorisation + lifecycle) and one authenticated WebSocket (signalling + live state).
Audio never passes through this server: it flows peer-to-peer over WebRTC (via TURN when a direct path is impossible)."""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Any, Literal
from urllib.parse import urlsplit

import anyio
import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.rate_limit import limiter
from app.core.security import decode_token
from app.db.models import Call, CallEvent, User
from app.db.session import SessionLocal, get_db
from app.deps import current_user
from app.rtc import service as svc
from app.rtc import state as st
from app.rtc.hub import build_events, hub

log = logging.getLogger("resolveiq.rtc")
router = APIRouter(prefix="/rtc", tags=["voice calls (WebRTC)"])

MAX_SDP = 20_000
MAX_CANDIDATE = 2_000
WS_IDLE_S = 75
WS_BURST = 240          # messages per 10 s per socket (ICE gathering is bursty, abuse is not)


def _err(e: svc.RtcError) -> HTTPException:
    return HTTPException(e.status, {"code": e.code, "message": e.message})


def _push(db: Session, ob: svc.Outbox) -> None:
    hub.deliver_threadsafe(build_events(db, ob))


# ------------------------------------------------------------------ REST
@router.get("/config")
def config(user: User = Depends(current_user)):
    """STUN + short-lived TURN credentials for this user. The permanent TURN secret never leaves the backend."""
    return svc.ice_config(user)


@router.get("/calls/current")
def current(user: User = Depends(current_user), db: Session = Depends(get_db)):
    call = svc.my_live_call(db, user)
    return {"call": svc.view(db, call) if call else None, "you": svc.role_of(call, user) if call else None}


class RequestIn(BaseModel):
    escalation_id: uuid.UUID


@router.post("/calls", status_code=201)
@limiter.limit("20/minute")
def request_call(request: Request, body: RequestIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        call, ob, created = svc.request_call(db, user, body.escalation_id)
    except svc.RtcError as e:
        raise _err(e)
    _push(db, ob)
    return {"call": svc.view(db, call), "you": svc.role_of(call, user), "created": created}


def _act(fn, user, call_id, db):
    try:
        call, ob = fn(db, user, call_id)
    except svc.RtcError as e:
        raise _err(e)
    _push(db, ob)
    return {"call": svc.view(db, call), "you": svc.role_of(call, user)}


@router.post("/calls/{call_id}/accept")
@limiter.limit("60/minute")
def accept(request: Request, call_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _act(svc.accept, user, call_id, db)


@router.post("/calls/{call_id}/reject")
@limiter.limit("60/minute")
def reject(request: Request, call_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _act(svc.reject, user, call_id, db)


@router.post("/calls/{call_id}/cancel")
@limiter.limit("60/minute")
def cancel(request: Request, call_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _act(svc.cancel, user, call_id, db)


@router.post("/calls/{call_id}/end")
@limiter.limit("60/minute")
def end(request: Request, call_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _act(svc.end, user, call_id, db)


class FailIn(BaseModel):
    reason: Literal["ice_failed", "mic_unavailable", "mic_denied", "client_error", "connect_timeout"]


@router.post("/calls/{call_id}/fail")
@limiter.limit("30/minute")
def report_failure(request: Request, call_id: uuid.UUID, body: FailIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        call, role = svc.get_for(db, call_id, user)
        ob = svc.fail(db, call, body.reason, user, role)
    except svc.RtcError as e:
        raise _err(e)
    _push(db, ob)
    return {"call": svc.view(db, call), "you": role}


@router.get("/calls/{call_id}")
def get_call(call_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        call, role = svc.get_for(db, call_id, user)
    except svc.RtcError as e:
        raise _err(e)
    return {"call": svc.view(db, call), "you": role}


@router.get("/calls/{call_id}/events")
def call_events(call_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        svc.get_for(db, call_id, user)
    except svc.RtcError as e:
        raise _err(e)
    rows = db.scalars(select(CallEvent).where(CallEvent.call_id == call_id).order_by(CallEvent.created_at)).all()
    return {"items": [{"event": r.event, "from": r.from_state, "to": r.to_state, "by": r.actor_role, "at": r.created_at, "detail": r.detail} for r in rows]}


# ------------------------------------------------------------------ WebSocket signalling
class _Sdp(BaseModel):
    type: Literal["offer", "answer"]
    sdp: str = Field(max_length=MAX_SDP)


class _Cand(BaseModel):
    candidate: str = Field(max_length=MAX_CANDIDATE)
    sdpMid: str | None = Field(default=None, max_length=64)
    sdpMLineIndex: int | None = Field(default=None, ge=0, le=16)
    usernameFragment: str | None = Field(default=None, max_length=64)


class _Msg(BaseModel):
    type: str = Field(max_length=32)
    id: str | None = Field(default=None, max_length=64)           # client message id: duplicates are ignored
    call_id: uuid.UUID | None = None
    escalation_id: uuid.UUID | None = None
    sdp: _Sdp | None = None
    candidate: _Cand | None = None
    restart: bool = False
    reason: str | None = Field(default=None, max_length=48)


def _authenticate(token: str) -> User | None:
    try:
        data = decode_token(token, "access")
        if data.get("scope") == "diag":                       # the Browser Agent's read-only session may never place calls
            return None
        with SessionLocal() as db:
            u = db.get(User, uuid.UUID(data["sub"]))
            if u and u.is_active:
                db.expunge(u)
                return u
    except (jwt.PyJWTError, ValueError, KeyError):
        return None
    return None


def _origin_ok(ws: WebSocket) -> bool:
    origin = ws.headers.get("origin")
    if not origin:
        return True                                           # non-browser clients (tests); browsers always send Origin
    if origin in get_settings().cors_list:
        return True
    host = ws.headers.get("host", "")
    return urlsplit(origin).netloc == host                    # same-origin (e.g. through the Vite proxy on a LAN address)


async def _db(fn, *a):
    def run():
        with SessionLocal() as db:
            return fn(db, *a)
    return await anyio.to_thread.run_sync(run)


async def _flush(fn, *a) -> Any:
    """Run a service function in a thread, push what it produced, return the primary result."""
    def run(db: Session):
        res = fn(db, *a)
        ob = res[1] if isinstance(res, tuple) else res
        evs = build_events(db, ob) if isinstance(ob, svc.Outbox) else []
        call = res[0] if isinstance(res, tuple) else None
        return (svc.view(db, call) if isinstance(call, Call) else None), evs
    v, evs = await _db(run)
    await hub.deliver(evs)
    return v


def _snapshot(db: Session, user: User) -> dict:
    call = svc.my_live_call(db, user)
    if call:
        hub.remember(call)
    return {"call": svc.view(db, call) if call else None, "you": svc.role_of(call, user) if call else None}


@router.websocket("/ws")
async def signalling(ws: WebSocket):
    if not _origin_ok(ws):
        await ws.close(code=4403)
        return
    await ws.accept()
    hub.loop = asyncio.get_running_loop()
    try:                                                      # the token travels in the first message, never in the URL (logs)
        first = await asyncio.wait_for(ws.receive_json(), 8)
        user = _authenticate(str(first.get("token", ""))) if isinstance(first, dict) and first.get("type") == "auth" else None
    except (asyncio.TimeoutError, WebSocketDisconnect, ValueError, RuntimeError):
        user = None
    if user is None:
        await ws.close(code=4401)
        return
    hub.register(user.id, user.role, ws)
    stamps: list[float] = []
    try:
        snap = await _db(_snapshot, user)
        await ws.send_json({"type": "session.ready", **snap, "ts": time.time()})
        await _replay(user, snap)
        while True:
            try:
                raw = await asyncio.wait_for(ws.receive_json(), WS_IDLE_S)
            except asyncio.TimeoutError:
                await ws.close(code=4408)
                return
            t = time.time()
            stamps[:] = [x for x in stamps if t - x < 10] + [t]
            if len(stamps) > WS_BURST:
                await ws.close(code=4429)
                return
            try:
                msg = _Msg.model_validate(raw)
            except ValidationError:
                await ws.send_json({"type": "error", "code": "bad_message", "message": "Malformed message"})
                continue
            await _dispatch(ws, user, msg)
    except (WebSocketDisconnect, RuntimeError, ValueError):
        pass
    except Exception:  # noqa: BLE001 - never leak internals to the socket, never crash the server
        log.exception("signalling error")
        try:
            await ws.close(code=1011)
        except Exception:  # noqa: BLE001
            pass
    finally:
        hub.unregister(user.id, ws)


async def _replay(user: User, snap: dict) -> None:
    """A participant that was briefly offline gets the signalling it missed (SDP/ICE are only ever held in memory)."""
    call = snap.get("call")
    if not call:
        return
    info = hub.info.get(uuid.UUID(call["id"]))
    if info and info.pending.get(user.id):
        items, info.pending[user.id] = info.pending[user.id], []
        for p in items:
            await hub.send(user.id, p)


async def _dispatch(ws: WebSocket, user: User, m: _Msg) -> None:
    async def err(e: svc.RtcError | str, code: str = "error"):
        if isinstance(e, svc.RtcError):
            await ws.send_json({"type": "error", "code": e.code, "message": e.message, "ref": m.type, "call_id": str(m.call_id) if m.call_id else None})
        else:
            await ws.send_json({"type": "error", "code": code, "message": e, "ref": m.type})

    try:
        t = m.type
        if t == "ping":
            await ws.send_json({"type": "pong", "ts": time.time()})
        elif t == "sync":
            await ws.send_json({"type": "call.state", **await _db(_snapshot, user), "ts": time.time()})
        elif t == "call.request" and m.escalation_id:
            def go(db: Session):
                _, ob, _c = svc.request_call(db, user, m.escalation_id)
                return build_events(db, ob)
            await hub.deliver(await _db(go))
        elif t in ("call.accept", "call.reject", "call.cancel", "call.end") and m.call_id:
            fn = {"call.accept": svc.accept, "call.reject": svc.reject, "call.cancel": svc.cancel, "call.end": svc.end}[t]
            await _flush(fn, user, m.call_id)
        elif t in ("call.offer", "call.answer", "call.ice_candidate") and m.call_id:
            await _relay(user, m)
        elif t == "call.connected" and m.call_id:
            await _connected(user, m)
        elif t == "call.disconnected" and m.call_id:
            await _media_lost(user, m)
        elif t == "call.failed" and m.call_id:
            await _failed(user, m)
        else:
            await err("Unknown or incomplete message", "bad_message")
    except svc.RtcError as e:
        await err(e)


def _info_for(db: Session, user: User, call_id: uuid.UUID):
    info = hub.get(db, call_id)
    role = info.role_of(user.id) if info else None
    if info is None or role is None:
        raise svc.RtcError(404, "not_found", "Call not found")           # same answer for "doesn't exist" and "not yours"
    return info, role


async def _relay(user: User, m: _Msg) -> None:
    info, role = await _db(_info_for, user, m.call_id)
    if info.state not in st.SIGNALLING:
        raise svc.RtcError(409, "invalid_state", f"The call is {info.state}; signalling is not accepted.")
    if m.id:
        if m.id in info.seen:
            return                                                        # duplicate delivery: already handled
        info.seen.append(m.id)
    payload: dict[str, Any] = {"type": m.type, "call_id": str(m.call_id), "from": role, "id": m.id}
    if m.type == "call.offer":
        if role != info.initiator:
            raise svc.RtcError(403, "not_offerer", "Only the person who started the call sends the offer.")
        if not m.sdp or m.sdp.type != "offer":
            raise svc.RtcError(422, "bad_sdp", "Offer expected.")
        payload.update(sdp=m.sdp.model_dump(), restart=m.restart)
        info.reports.clear()
    elif m.type == "call.answer":
        if role == info.initiator:
            raise svc.RtcError(403, "not_answerer", "Only the person being called sends the answer.")
        if not m.sdp or m.sdp.type != "answer":
            raise svc.RtcError(422, "bad_sdp", "Answer expected.")
        payload.update(sdp=m.sdp.model_dump())
    else:
        payload.update(candidate=m.candidate.model_dump() if m.candidate else None)   # null = end of candidates
    target = info.other(role)
    if not await hub.send(target, payload):
        buf = info.pending.setdefault(target, [])
        if len(buf) < 80:
            buf.append(payload)                                           # delivered when the peer reconnects
    if m.type == "call.offer" and info.state == st.ACCEPTED:
        def go(db: Session):
            call = db.get(Call, m.call_id)
            return build_events(db, svc.mark_offer(db, call))
        await hub.deliver(await _db(go))


async def _connected(user: User, m: _Msg) -> None:
    info, role = await _db(_info_for, user, m.call_id)
    if info.state not in (st.CONNECTING, st.ACCEPTED):
        if info.state == st.CONNECTED:
            return
        raise svc.RtcError(409, "invalid_state", f"The call is {info.state}.")
    info.reports.add(role)
    if info.reports >= {"student", "admin"}:                              # CONNECTED only when BOTH peer connections confirm it
        def go(db: Session):
            call = db.get(Call, m.call_id)
            return build_events(db, svc.mark_connected(db, call))
        await hub.deliver(await _db(go))


async def _media_lost(user: User, m: _Msg) -> None:
    info, role = await _db(_info_for, user, m.call_id)
    info.reports.discard(role)
    if info.state == st.CONNECTED:
        info.reports.clear()
        def go(db: Session):
            call = db.get(Call, m.call_id)
            return build_events(db, svc.mark_media_lost(db, call, role))
        await hub.deliver(await _db(go))
    peer = info.other(role)
    await hub.send(peer, {"type": "call.disconnected", "call_id": str(m.call_id), "from": role, "ts": time.time()})


async def _failed(user: User, m: _Msg) -> None:
    info, role = await _db(_info_for, user, m.call_id)
    reason = m.reason if m.reason in svc.CLIENT_FAIL_REASONS else "client_error"
    def go(db: Session):
        call = db.get(Call, m.call_id)
        return build_events(db, svc.fail(db, call, reason, user, role))
    await hub.deliver(await _db(go))


# ------------------------------------------------------------------ background timeouts
async def sweeper_loop() -> None:
    while True:
        await asyncio.sleep(5)
        try:
            def run():
                with SessionLocal() as db:
                    return [e for ob in svc.sweep(db, hub.present) for e in build_events(db, ob)]
            await hub.deliver(await anyio.to_thread.run_sync(run))
        except Exception:  # noqa: BLE001
            log.exception("call sweeper failed")
