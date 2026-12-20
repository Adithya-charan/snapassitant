"""Developer Mode API: admin-only and OFF unless DEVELOPER_MODE=true. Produces only mode='developer' data."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import User
from app.db.session import get_db
from app.deps import require_roles
from app.devmode import scenarios as sc

router = APIRouter(prefix="/dev", tags=["developer mode (testing only)"])


def _gate(user: User = Depends(require_roles("admin"))) -> User:
    if not get_settings().developer_mode:
        raise HTTPException(404, "Developer Mode is disabled (set DEVELOPER_MODE=true)")
    return user


@router.get("/status")
def status(user: User = Depends(require_roles("agent", "admin"))):
    return {"enabled": get_settings().developer_mode, "label": "Developer Mode creates SIMULATED data on throw-away fixture users. It never touches real students."}


@router.get("/scenarios")
def scenarios(_: User = Depends(_gate)):
    return {"label": "SIMULATED", "items": [{"id": s.id, "title": s.title, "description": s.description, "negative_control": s.expect_kind is None,
                                           "expect": {"kind": s.expect_kind, "root_cause": s.expect_root, "outcome": s.expect_outcome}, "notes": s.notes} for s in sc.SCENARIOS]}


@router.post("/scenarios/{sid}/run")
def run(sid: str, browser: bool = False, _: User = Depends(_gate), db: Session = Depends(get_db)):
    if sid not in sc.BY_ID:
        raise HTTPException(404, "Unknown scenario")
    return sc.run(db, sid, browser=browser)


@router.post("/evaluate")
def evaluate(_: User = Depends(_gate), db: Session = Depends(get_db)):
    return sc.evaluate(db)


@router.delete("/fixtures")
def cleanup(_: User = Depends(_gate), db: Session = Depends(get_db)):
    return {"deleted_fixture_users": sc.cleanup(db)}
