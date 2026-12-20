"""Voice-call coordination: authorisation, lifecycle, persistence, chat notes, TURN credentials.

Nothing here touches audio. Clients exchange SDP/ICE through the WebSocket hub; this module decides who may do what and
records every important state change. All functions are synchronous (called from threads) and commit their own work."""
from __future__ import annotations

import base64
import hashlib
import hmac
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Agent, AgentAvailability, Call, CallEvent, Conversation, Escalation, Message, User
from app.rtc import state as st
from app.schemas.support import MessageOut


class RtcError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


@dataclass
class Outbox:
    """What to push over WebSocket after the transaction committed."""
    calls: list[tuple[uuid.UUID, str, dict]] = field(default_factory=list)       # (call_id, event type, extra)
    messages: list[tuple] = field(default_factory=list)                          # (conversation_id, MessageOut json[, recipient user ids])
    queue_changed: bool = False


def now() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------ lookups and authorisation
def _esc_agent(db: Session, esc: Escalation) -> Agent | None:
    return db.get(Agent, esc.accepted_by_agent_id) if esc.accepted_by_agent_id else None


def role_of(call: Call, user: User) -> str | None:
    if call.student_id == user.id:
        return "student"
    if call.admin_user_id == user.id:
        return "admin"
    return None


def get_for(db: Session, call_id: uuid.UUID, user: User) -> tuple[Call, str]:
    """404 (not 403) for anyone who is not a participant: guessing a call id reveals nothing."""
    call = db.get(Call, call_id)
    role = role_of(call, user) if call and call.transport == "webrtc" else None
    if not call or role is None:
        raise RtcError(404, "not_found", "Call not found")
    return call, role


def _iso(d: datetime | None) -> str | None:
    return d.isoformat() if d else None


_STATIC: dict[tuple[uuid.UUID, uuid.UUID | None], dict] = {}


def _static(db: Session, call: Call) -> dict:
    """Who/what a call is about never changes once an admin is attached, so it is looked up once (it is on the signalling hot path)."""
    key = (call.id, call.admin_user_id)
    hit = _STATIC.get(key)
    if hit is None:
        esc = db.get(Escalation, call.escalation_id)
        stu = db.get(User, call.student_id) if call.student_id else None
        adm = db.get(User, call.admin_user_id) if call.admin_user_id else None
        hit = {"escalation_id": str(call.escalation_id), "conversation_id": str(esc.conversation_id) if esc else None,
               "ticket_id": str(esc.ticket_id) if esc and esc.ticket_id else None, "initiated_by": call.initiated_by,
               "student": {"id": str(stu.id), "name": stu.name} if stu else None, "admin": {"id": str(adm.id), "name": adm.name} if adm else None}
        if len(_STATIC) > 500:
            _STATIC.clear()
        _STATIC[key] = hit
    return hit


def view(db: Session, call: Call) -> dict:
    """JSON-safe snapshot of a call (sent over WebSocket and REST alike)."""
    return {"id": str(call.id), "state": call.status, **_static(db, call),
            "created_at": _iso(call.created_at), "accepted_at": _iso(call.accepted_at), "connected_at": _iso(call.connected_at), "ended_at": _iso(call.ended_at),
            "duration_s": call.duration_s, "failure_reason": call.failure_reason, "end_reason": call.end_reason}


# ------------------------------------------------------------------ lifecycle primitives
def _event(db: Session, call: Call, actor: User | None, role: str, event: str, frm: str | None, to: str | None, detail: dict | None = None) -> None:
    db.add(CallEvent(call_id=call.id, actor_user_id=actor.id if actor else None, actor_role=role, event=event, from_state=frm, to_state=to, detail=detail))


def _note(db: Session, call: Call, ob: Outbox, text: str, event: str) -> None:
    esc = db.get(Escalation, call.escalation_id)
    m = Message(conversation_id=esc.conversation_id, role="system", content=text, meta={"call_id": str(call.id), "call_event": event})
    db.add(m)
    db.flush()
    db.refresh(m)
    ob.messages.append((esc.conversation_id, MessageOut.model_validate(m).model_dump(mode="json"), [u for u in (call.student_id, call.admin_user_id) if u]))


def _go(db: Session, call: Call, to: str, actor: User | None, role: str, ob: Outbox, event: str, *, reason: str | None = None) -> None:
    frm = call.status
    if frm == to:
        return
    if not st.can(frm, to):
        raise RtcError(409, "invalid_state", f"The call is {frm}; it cannot become {to}.")
    t = now()
    call.status, call.state_at = to, t
    if to == st.ACCEPTED:
        call.accepted_at = t
    if to == st.CONNECTED and not call.connected_at:
        call.connected_at = call.started_at = t
    if to in st.TERMINAL:
        call.ended_at = t
        call.end_reason = reason or event
        if to == st.FAILED:
            call.failure_reason = reason
        if call.connected_at:
            call.duration_s = max(0, int((t - call.connected_at).total_seconds()))
    _event(db, call, actor, role, event, frm, to, {"reason": reason} if reason else None)
    ob.calls.append((call.id, "call." + event, {"reason": reason} if reason else {}))


def _free_admin(db: Session, call: Call) -> None:
    """Admin is 'busy' only while a call is live; text support continues regardless."""
    esc = db.get(Escalation, call.escalation_id)
    if esc and esc.accepted_by_agent_id:
        av = db.scalar(select(AgentAvailability).where(AgentAvailability.agent_id == esc.accepted_by_agent_id))
        if av and av.status == "busy":
            av.status = "available"


def live_call(db: Session, escalation_id: uuid.UUID) -> Call | None:
    return db.scalar(select(Call).where(Call.escalation_id == escalation_id, Call.transport == "webrtc", Call.status.in_(st.LIVE))
                     .order_by(Call.created_at.desc()))


def my_live_call(db: Session, user: User) -> Call | None:
    col = Call.student_id if user.role == "student" else Call.admin_user_id
    return db.scalar(select(Call).where(col == user.id, Call.transport == "webrtc", Call.status.in_(st.LIVE)).order_by(Call.created_at.desc()))


# ------------------------------------------------------------------ actions
def request_call(db: Session, user: User, escalation_id: uuid.UUID) -> tuple[Call, Outbox, bool]:
    esc = db.get(Escalation, escalation_id)
    conv = db.get(Conversation, esc.conversation_id) if esc else None
    if not esc or not conv:
        raise RtcError(404, "not_found", "Support request not found")
    agent = _esc_agent(db, esc)
    if user.role == "student":
        if conv.student_id != user.id:
            raise RtcError(404, "not_found", "Support request not found")
        role = "student"
    elif agent is not None and agent.user_id == user.id:
        role = "admin"
    else:
        raise RtcError(403, "not_assigned", "Accept or assign this request to yourself before calling the student.")
    if esc.status not in ("pending", "accepted"):
        raise RtcError(409, "request_closed", f"This support request is {esc.status}.")
    ob = Outbox()
    existing = live_call(db, esc.id)
    if existing:
        return existing, ob, False
    if my_live_call(db, user):
        raise RtcError(409, "busy", "You are already in another call.")
    call = Call(escalation_id=esc.id, transport="webrtc", status=st.REQUESTED, video=False, initiated_by=role, student_id=conv.student_id,
                admin_user_id=agent.user_id if agent else None, state_at=now())
    db.add(call)
    db.flush()
    _event(db, call, user, role, "requested", None, st.REQUESTED)
    ob.calls.append((call.id, "call.requested", {}))
    if role == "student":
        if call.admin_user_id:
            _go(db, call, st.RINGING, None, "system", ob, "ringing")
            _note(db, call, ob, "You asked for a voice call. Waiting for the support agent to pick up.", "requested")
        else:
            _go(db, call, st.WAITING, None, "system", ob, "waiting_for_admin")
            _note(db, call, ob, "Voice call requested. It will ring as soon as a support agent accepts your request.", "requested")
        ob.queue_changed = True
    else:
        _go(db, call, st.RINGING, None, "system", ob, "ringing")
        _note(db, call, ob, "The support agent is calling you.", "requested")
    db.commit()
    return call, ob, True


def accept(db: Session, user: User, call_id: uuid.UUID) -> tuple[Call, Outbox]:
    call, role = get_for(db, call_id, user)
    ob = Outbox()
    if role == call.initiated_by:
        raise RtcError(403, "not_callee", "Only the person being called can accept.")
    if call.status in (st.ACCEPTED, st.CONNECTING, st.CONNECTED):
        return call, ob                                    # duplicate accept: idempotent
    _go(db, call, st.ACCEPTED, user, role, ob, "accepted")
    esc = db.get(Escalation, call.escalation_id)
    av = db.scalar(select(AgentAvailability).join(Agent, Agent.id == AgentAvailability.agent_id).where(Agent.user_id == call.admin_user_id))
    if av:
        av.status = "busy"
    _note(db, call, ob, "Voice call accepted. Connecting audio…", "accepted")
    db.commit()
    return call, ob


def reject(db: Session, user: User, call_id: uuid.UUID) -> tuple[Call, Outbox]:
    call, role = get_for(db, call_id, user)
    ob = Outbox()
    if role == call.initiated_by:
        raise RtcError(403, "not_callee", "Only the person being called can decline. Use cancel instead.")
    if call.status == st.REJECTED:
        return call, ob
    _go(db, call, st.REJECTED, user, role, ob, "rejected", reason="declined")
    _note(db, call, ob, "Voice call declined. You can keep chatting here.", "rejected")
    db.commit()
    return call, ob


def cancel(db: Session, user: User, call_id: uuid.UUID) -> tuple[Call, Outbox]:
    call, role = get_for(db, call_id, user)
    ob = Outbox()
    if role != call.initiated_by:
        raise RtcError(403, "not_caller", "Only the person who started the call can cancel it.")
    if call.status == st.CANCELLED:
        return call, ob
    _go(db, call, st.CANCELLED, user, role, ob, "cancelled", reason="cancelled_by_caller")
    _note(db, call, ob, "Voice call cancelled.", "cancelled")
    ob.queue_changed = True
    db.commit()
    return call, ob


def end(db: Session, user: User, call_id: uuid.UUID, reason: str = "ended_by_participant") -> tuple[Call, Outbox]:
    call, role = get_for(db, call_id, user)
    if call.status in st.PRE_ANSWER:
        return cancel(db, user, call_id) if role == call.initiated_by else reject(db, user, call_id)
    ob = Outbox()
    if call.status in st.TERMINAL:
        return call, ob                                    # already over: idempotent, nothing to claim twice
    _go(db, call, st.ENDED, user, role, ob, "ended", reason=reason)
    _free_admin(db, call)
    d = call.duration_s
    _note(db, call, ob, "Voice call ended" + (f" after {d // 60}m {d % 60:02d}s." if d is not None else " before audio connected.") +
          " This support conversation is still open.", "ended")
    db.commit()
    return call, ob


def fail(db: Session, call: Call, reason: str, actor: User | None = None, role: str = "system") -> Outbox:
    ob = Outbox()
    if call.status in st.TERMINAL:
        return ob
    _go(db, call, st.FAILED, actor, role, ob, "failed", reason=reason)
    _free_admin(db, call)
    _note(db, call, ob, f"The voice call could not be completed ({FAIL_TEXT.get(reason, reason)}). You can keep chatting here.", "failed")
    ob.queue_changed = True
    db.commit()
    return ob


FAIL_TEXT = {"no_admin_available": "no agent was available", "ring_timeout": "nobody answered", "connect_timeout": "audio could not be connected",
             "ice_failed": "the network connection failed", "peer_disconnected": "the other person disconnected", "mic_unavailable": "microphone unavailable",
             "mic_denied": "microphone permission denied", "client_error": "a technical error occurred"}
CLIENT_FAIL_REASONS = {"ice_failed", "mic_unavailable", "mic_denied", "client_error", "connect_timeout"}


def mark_offer(db: Session, call: Call) -> Outbox:
    ob = Outbox()
    if call.status == st.ACCEPTED:
        _go(db, call, st.CONNECTING, None, "system", ob, "connecting")
        db.commit()
    return ob


def mark_connected(db: Session, call: Call) -> Outbox:
    ob = Outbox()
    if call.status in (st.ACCEPTED, st.CONNECTING):
        if call.status == st.ACCEPTED:
            _go(db, call, st.CONNECTING, None, "system", ob, "connecting")
        _go(db, call, st.CONNECTED, None, "system", ob, "connected")
        _note(db, call, ob, "Voice call connected.", "connected")
        db.commit()
    return ob


def mark_media_lost(db: Session, call: Call, role: str) -> Outbox:
    ob = Outbox()
    if call.status == st.CONNECTED:
        _go(db, call, st.CONNECTING, None, role, ob, "disconnected")
        db.commit()
    return ob


def on_escalation_accepted(db: Session, esc: Escalation, agent: Agent) -> tuple[Call | None, Outbox]:
    """A student asked for a call before any agent had the request: now that one does, it starts ringing for them."""
    ob = Outbox()
    ob.queue_changed = True
    call = db.scalar(select(Call).where(Call.escalation_id == esc.id, Call.transport == "webrtc", Call.status == st.WAITING))
    if call:
        call.admin_user_id = agent.user_id
        _go(db, call, st.RINGING, None, "system", ob, "ringing")
        db.flush()
    return call, ob


def sweep(db: Session, present: "callable[[uuid.UUID], bool]") -> list[Outbox]:
    """Timeouts and lost participants. `present(user_id)` says whether the user has a live signalling connection."""
    s, t, out = get_settings(), now(), []
    for call in db.scalars(select(Call).where(Call.transport == "webrtc", Call.status.in_(st.LIVE))):
        age = (t - (call.state_at or call.created_at)).total_seconds()
        if call.status == st.WAITING and age > s.rtc_wait_admin_timeout_s:
            out.append(fail(db, call, "no_admin_available"))
        elif call.status == st.RINGING and age > s.rtc_ring_timeout_s:
            out.append(fail(db, call, "ring_timeout"))
        elif call.status in (st.ACCEPTED, st.CONNECTING) and age > s.rtc_connect_timeout_s:
            out.append(fail(db, call, "connect_timeout"))
        elif call.status in st.SIGNALLING:
            gone = [u for u in (call.student_id, call.admin_user_id) if u and not present(u)]
            if gone and age > s.rtc_peer_grace_s:          # `present` already allows a reconnect window; age keeps brand-new calls safe
                if call.status == st.CONNECTED:
                    ob = Outbox()
                    _go(db, call, st.ENDED, None, "system", ob, "ended", reason="peer_disconnected")
                    _free_admin(db, call)
                    _note(db, call, ob, "Voice call ended because a participant went offline. This support conversation is still open.", "ended")
                    db.commit()
                    out.append(ob)
                else:
                    out.append(fail(db, call, "peer_disconnected"))
    return out


# ------------------------------------------------------------------ ICE servers (STUN + short-lived TURN credentials)
def ice_config(user: User) -> dict:
    s = get_settings()
    servers: list[dict] = []
    stun = [u.strip() for u in s.stun_urls.split(",") if u.strip()]
    if stun:
        servers.append({"urls": stun})
    turn = [u.strip() for u in s.turn_urls.split(",") if u.strip()]
    ttl = s.turn_ttl_s
    if turn and s.turn_shared_secret:
        username = f"{int(time.time()) + ttl}:{user.id}"          # coturn "TURN REST API" scheme: the name carries the expiry
        cred = base64.b64encode(hmac.new(s.turn_shared_secret.encode(), username.encode(), hashlib.sha1).digest()).decode()
        servers.append({"urls": turn, "username": username, "credential": cred})
    return {"iceServers": servers, "turn_configured": bool(turn and s.turn_shared_secret), "ttl_s": ttl,
            "relay_only": bool(s.rtc_force_relay and turn and s.turn_shared_secret)}
