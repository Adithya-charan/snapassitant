"""Authorised account data. The LLM never decides payment/access facts; it only reads what this returns.

SimulatedPlatform reads the sim_* tables. Swap in a real Techsnap API client with the same method."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import SimEnrollment, SimPayment, SimStudent


@dataclass
class AccountSnapshot:
    simulated: bool
    email_verified: bool | None
    payment_status: str | None      # success | pending | failed | None
    amount_inr: int | None
    course_code: str | None
    access_status: str | None       # active | not_granted | expired | None

    def as_facts(self) -> dict:
        return {"simulated": self.simulated, "payment_status": self.payment_status, "amount_inr": self.amount_inr,
                "course": self.course_code, "access_status": self.access_status, "email_verified": self.email_verified}


class PlatformAdapter(Protocol):
    def snapshot(self, student_ref: str | None) -> AccountSnapshot | None: ...


class SimulatedPlatform:
    def __init__(self, db: Session):
        self.db = db

    def snapshot(self, student_ref: str | None) -> AccountSnapshot | None:
        if not student_ref:
            return None
        st = self.db.scalar(select(SimStudent).where(SimStudent.ref == student_ref))
        if not st:
            return None
        pay = self.db.scalar(select(SimPayment).where(SimPayment.student_ref == student_ref).order_by(SimPayment.paid_at.desc()))
        enr = self.db.scalar(select(SimEnrollment).where(SimEnrollment.student_ref == student_ref))
        return AccountSnapshot(True, st.email_verified, pay.status if pay else None, pay.amount_inr if pay else None,
                               (pay.course_code if pay else None) or (enr.course_code if enr else None),
                               enr.access_status if enr else None)
