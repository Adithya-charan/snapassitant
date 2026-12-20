"""Records every structured agent message of a run. This is both the audit trail and the 'agent trace' shown to staff."""
from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db.models import AgentMessageRow, AgentRun


class Bus:
    def __init__(self, db: Session, incident_id: uuid.UUID, phase: str):
        self.db, self.seq = db, 0
        self.run = AgentRun(incident_id=incident_id, phase=phase)
        db.add(self.run)
        db.flush()

    def send(self, sender: str, recipient: str, typ: str, payload: BaseModel | dict) -> None:
        self.seq += 1
        data = payload.model_dump(mode="json") if isinstance(payload, BaseModel) else payload
        self.db.add(AgentMessageRow(run_id=self.run.id, seq=self.seq, sender=sender, recipient=recipient, type=typ, payload=_trim(data)))
        self.db.flush()

    def finish(self, status: str, outcome: dict | None = None) -> None:
        self.run.status, self.run.outcome = status, outcome
        self.run.finished_at = datetime.now(timezone.utc)
        self.db.flush()


def _trim(d: dict, limit: int = 4000) -> dict:
    import json
    s = json.dumps(d, default=str)
    return d if len(s) <= limit else {"truncated": True, "preview": s[:limit]}


class Agent:
    """Base class: __call__ logs the typed request and typed response around run()."""
    name = "agent"

    def __call__(self, bus: Bus, request: BaseModel) -> BaseModel:
        bus.send("supervisor", self.name, type(request).__name__, request)
        t0 = time.perf_counter()
        result = self.run(bus, request)
        bus.send(self.name, "supervisor", type(result).__name__, result)
        bus.db.flush()
        self.last_ms = int((time.perf_counter() - t0) * 1000)
        return result

    def run(self, bus: Bus, request: BaseModel) -> BaseModel:  # pragma: no cover - interface
        raise NotImplementedError
