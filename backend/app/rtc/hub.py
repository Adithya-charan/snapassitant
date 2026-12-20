"""In-process registry of authenticated signalling sockets, plus the small per-call cache used to relay SDP/ICE without a
database round trip per message. Single process by design (documented): scaling out needs a pub/sub layer (e.g. Redis)."""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections import deque
from dataclasses import dataclass, field

from fastapi import WebSocket
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Agent, Call, Conversation, Escalation
from app.rtc import service as svc
from app.rtc import state as st

log = logging.getLogger("resolveiq.rtc")
MAX_BUFFER = 80


@dataclass
class CallInfo:
    call_id: uuid.UUID
    student_id: uuid.UUID | None
    admin_id: uuid.UUID | None
    initiator: str
    state: str
    reports: set[str] = field(default_factory=set)               # roles that confirmed "my peer connection is connected"
    seen: deque = field(default_factory=lambda: deque(maxlen=300))   # message ids already handled (duplicate protection)
    pending: dict[uuid.UUID, list[dict]] = field(default_factory=dict)  # signalling for a peer that is briefly offline

    def role_of(self, uid: uuid.UUID) -> str | None:
        return "student" if uid == self.student_id else "admin" if uid == self.admin_id else None

    def other(self, role: str) -> uuid.UUID | None:
        return self.admin_id if role == "student" else self.student_id


class Hub:
    def __init__(self) -> None:
        self.conns: dict[uuid.UUID, set[WebSocket]] = {}
        self.roles: dict[uuid.UUID, str] = {}
        self.left_at: dict[uuid.UUID, float] = {}
        self.info: dict[uuid.UUID, CallInfo] = {}
        self.loop: asyncio.AbstractEventLoop | None = None
        self.started = time.time()

    # ---- connections
    def register(self, uid: uuid.UUID, role: str, ws: WebSocket) -> None:
        self.conns.setdefault(uid, set()).add(ws)
        self.roles[uid] = role

    def unregister(self, uid: uuid.UUID, ws: WebSocket) -> None:
        s = self.conns.get(uid)
        if s:
            s.discard(ws)
            if not s:
                self.conns.pop(uid, None)
                self.left_at[uid] = time.time()

    def online(self, uid: uuid.UUID | None) -> bool:
        return bool(uid and self.conns.get(uid))

    def present(self, uid: uuid.UUID) -> bool:
        """Online now, or gone for less than the reconnect grace period."""
        return self.online(uid) or time.time() - self.left_at.get(uid, self.started) < get_settings().rtc_peer_grace_s

    def staff_online(self) -> list[uuid.UUID]:
        return [u for u in self.conns if self.roles.get(u) in ("agent", "admin")]

    # ---- sending
    async def send(self, uid: uuid.UUID | None, payload: dict) -> bool:
        if not uid:
            return False
        ok = False
        for ws in list(self.conns.get(uid, ())):
            try:
                await ws.send_json(payload)
                ok = True
            except Exception:  # noqa: BLE001 - a dead socket must not break delivery to the others
                self.conns.get(uid, set()).discard(ws)
        return ok

    async def deliver(self, items: list[tuple[uuid.UUID, dict]]) -> None:
        for uid, payload in items:
            await self.send(uid, payload)

    def deliver_threadsafe(self, items: list[tuple[uuid.UUID, dict]]) -> None:
        if not items or self.loop is None or self.loop.is_closed():
            return
        try:
            asyncio.run_coroutine_threadsafe(self.deliver(items), self.loop)
        except RuntimeError:
            pass

    # ---- per-call cache
    def remember(self, call: Call) -> CallInfo:
        old = self.info.get(call.id)
        info = CallInfo(call.id, call.student_id, call.admin_user_id, call.initiated_by or "student", call.status)
        if old:
            info.reports, info.seen, info.pending = old.reports, old.seen, old.pending
        if call.status in st.TERMINAL:
            self.info.pop(call.id, None)
            return info
        if call.status in (st.CONNECTING, st.ACCEPTED, st.RINGING):
            info.reports.clear()
        self.info[call.id] = info
        return info

    def get(self, db: Session, call_id: uuid.UUID) -> CallInfo | None:
        if call_id in self.info:
            return self.info[call_id]
        call = db.get(Call, call_id)
        if not call or call.transport != "webrtc":
            return None
        return self.remember(call)


hub = Hub()


def build_events(db: Session, ob: svc.Outbox) -> list[tuple[uuid.UUID, dict]]:
    """Turn what the service did into per-recipient WebSocket payloads (and keep the relay cache current).
    Kept lean on purpose: it runs between a state change and the participants seeing it."""
    out: list[tuple[uuid.UUID, dict]] = []
    ts = time.time()
    views: dict[uuid.UUID, tuple[Call, dict]] = {}
    for call_id, typ, extra in ob.calls:
        if call_id not in views:
            call = db.get(Call, call_id)                              # expired by the commit: this single read reloads it
            views[call_id] = (call, svc.view(db, call))
        call, v = views[call_id]
        for uid, role in ((call.student_id, "student"), (call.admin_user_id, "admin")):
            if uid:
                out.append((uid, {"type": typ, "call": v, "you": role, "ts": ts, **extra}))
    for call, _ in views.values():
        hub.remember(call)
    for item in ob.messages:
        conv_id, msg, *rest = item
        if rest:
            who = set(rest[0])
        else:
            conv = db.get(Conversation, conv_id)
            who = {conv.student_id}
            esc = db.scalar(select(Escalation).where(Escalation.conversation_id == conv_id, Escalation.status == "accepted"))
            if esc and esc.accepted_by_agent_id:
                ag = db.get(Agent, esc.accepted_by_agent_id)
                if ag:
                    who.add(ag.user_id)
        out += [(u, {"type": "chat.message", "conversation_id": str(conv_id), "message": msg}) for u in who]
    if ob.queue_changed:
        out += [(u, {"type": "queue.changed", "ts": ts}) for u in hub.staff_online()]
    return out
