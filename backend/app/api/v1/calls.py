import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.common import agent_for
from app.db.models import Call, Conversation, Escalation, User
from app.db.session import get_db
from app.deps import current_user
from app.escalation import service as esc_svc
from app.integrations import livekit as lkint

router = APIRouter(tags=["calls"])


def _participant(db: Session, call_id: uuid.UUID, user: User):
    call = db.get(Call, call_id)
    esc = db.get(Escalation, call.escalation_id) if call else None
    if not call or not esc:
        raise HTTPException(404, "Call not found")
    conv = db.get(Conversation, esc.conversation_id)
    if user.role == "student":
        if conv.student_id != user.id:
            raise HTTPException(404, "Call not found")
        return call, esc, "student"
    ag = agent_for(db, user)
    if user.role != "admin" and esc.accepted_by_agent_id != ag.id:
        raise HTTPException(404, "Call not found")
    return call, esc, "agent"


@router.get("/calls/{call_id}/token")
def token(call_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    call, esc, role = _participant(db, call_id, user)
    if call.status not in ("ringing", "active"):
        raise HTTPException(409, f"Call is {call.status}")
    try:
        jwt = lkint.make_token(call.livekit_room, f"{role}:{user.id}", user.name, role=role)
        url = lkint.ws_url()
    except lkint.LiveKitNotConfigured:
        raise HTTPException(503, "Calling is not configured on this server")
    return {"token": jwt, "url": url, "room": call.livekit_room, "role": role, "video": call.video}


@router.get("/calls/{call_id}")
def status(call_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    call, _, _ = _participant(db, call_id, user)
    return {"id": str(call.id), "status": call.status, "video": call.video, "started_at": call.started_at,
            "ended_at": call.ended_at, "end_reason": call.end_reason}


@router.post("/calls/{call_id}/end")
def end(call_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    call, _, _ = _participant(db, call_id, user)
    esc_svc.end_call(db, call, "ended_by_participant")
    db.commit()
    return {"status": call.status}


@router.post("/webhooks/livekit")
async def livekit_webhook(request: Request, db: Session = Depends(get_db)):
    body = (await request.body()).decode()
    try:
        ev = lkint.verify_webhook(body, request.headers.get("Authorization", ""))
    except Exception:  # noqa: BLE001 - bad signature or unconfigured
        raise HTTPException(401, "Invalid webhook signature")
    room = ev.room.name if ev.room else ""
    call = db.scalar(select(Call).where(Call.livekit_room == room))
    if call:
        from datetime import datetime, timezone
        if ev.event == "participant_joined" and call.status == "ringing":
            call.status, call.started_at = "active", datetime.now(timezone.utc)
        elif ev.event == "room_finished":
            esc_svc.end_call(db, call, "room_finished")
        db.commit()
    return {"ok": True}
