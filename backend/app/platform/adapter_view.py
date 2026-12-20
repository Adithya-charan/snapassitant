from sqlalchemy.orm import Session

from app.platform.adapter import SimulatedPlatform


def snapshot_facts(db: Session, student_ref: str | None) -> dict | None:
    snap = SimulatedPlatform(db).snapshot(student_ref)
    return snap.as_facts() if snap else None
