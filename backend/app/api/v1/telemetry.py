from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.rate_limit import limiter
from app.db.models import User
from app.db.session import get_db
from app.deps import current_user
from app.monitoring.ingest import ingest

router = APIRouter(prefix="/telemetry", tags=["telemetry"])


class EventsIn(BaseModel):
    session_id: str = Field(min_length=4, max_length=64)
    events: list[dict] = Field(max_length=50)


@router.post("/events", status_code=202)
@limiter.limit("120/minute")
def events(request: Request, body: EventsIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Real browser telemetry. Always recorded as mode=production; Developer Mode has its own, separate entry point."""
    return ingest(db, user, body.session_id, body.events)
