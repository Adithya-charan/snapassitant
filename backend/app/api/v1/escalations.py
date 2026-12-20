import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.common import escalation_out, own_conversation
from app.db.models import Escalation, Message, User
from app.db.session import get_db
from app.deps import require_roles
from app.escalation import service as esc_svc
from app.schemas.support import CallbackIn, EscalationOut, HumanRequestIn

router = APIRouter(prefix="/escalations", tags=["escalations"])


def _own(db: Session, esc_id: uuid.UUID, user: User) -> Escalation:
    esc = db.get(Escalation, esc_id)
    if esc:
        own_conversation(db, esc.conversation_id, user)  # 404s for other students' escalations
    if not esc:
        raise HTTPException(404, "Escalation not found")
    return esc


@router.get("/availability")
def availability(user: User = Depends(require_roles("student")), db: Session = Depends(get_db)):
    return {"agents_available": bool(esc_svc.available_agents(db))}


@router.post("", response_model=EscalationOut, status_code=201)
def request_human(body: HumanRequestIn, user: User = Depends(require_roles("student")), db: Session = Depends(get_db)):
    conv = own_conversation(db, body.conversation_id, user)
    esc, online = esc_svc.create(db, conv, "user_request", video=body.video)
    db.add(Message(conversation_id=conv.id, role="system", meta={"escalation_id": str(esc.id)},
                   content="Connecting you to a support agent. They can already see this conversation." if online else
                   "No agent is online right now. Request a callback below, or keep chatting with me."))
    db.commit()
    from app.api.v1.agent import notify_queue
    notify_queue()
    return escalation_out(db, esc, online)


@router.get("/{esc_id}", response_model=EscalationOut)
def status(esc_id: uuid.UUID, user: User = Depends(require_roles("student")), db: Session = Depends(get_db)):
    esc_svc.expire_stale(db)
    db.commit()
    return escalation_out(db, _own(db, esc_id, user))


@router.post("/{esc_id}/callback", response_model=EscalationOut)
def callback(esc_id: uuid.UUID, body: CallbackIn, user: User = Depends(require_roles("student")), db: Session = Depends(get_db)):
    esc = _own(db, esc_id, user)
    if esc.status not in ("pending", "expired", "callback"):
        raise HTTPException(409, "This request can no longer be turned into a callback")
    esc_svc.request_callback(db, esc, body.phone, body.preferred_time)
    db.add(Message(conversation_id=esc.conversation_id, role="system", meta={"escalation_id": str(esc.id)},
                   content="Callback requested. A ticket was created with your full conversation, so you won't need to repeat yourself."))
    db.commit()
    return escalation_out(db, esc)


@router.post("/{esc_id}/cancel", response_model=EscalationOut)
def cancel(esc_id: uuid.UUID, user: User = Depends(require_roles("student")), db: Session = Depends(get_db)):
    esc = _own(db, esc_id, user)
    if esc.status == "pending":
        esc.status = "cancelled"
        db.commit()
        from app.api.v1.agent import notify_queue
        notify_queue()
    return escalation_out(db, esc)
