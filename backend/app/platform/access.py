"""Course-access decisions for the DEMO platform. Reads the simulated sim_* tables (SimulatedPlatform).
Used by the playback endpoint AND by diagnostics, so both see the same facts."""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import SimEnrollment, SimPayment, SimStudent, User
from app.platform.catalog import COURSE_BY_CODE


@dataclass
class Access:
    allowed: bool
    code: str                  # OK | NO_ACCOUNT | NOT_ENROLLED | PAYMENT_PENDING | PAYMENT_FAILED | ACCESS_NOT_GRANTED | ACCESS_EXPIRED
    message: str
    payment_status: str | None = None
    access_status: str | None = None


def ensure_student_ref(db: Session, user: User) -> str:
    """Give a website student a (simulated) Techsnap student record the first time they need one."""
    if user.techsnap_student_ref:
        return user.techsnap_student_ref
    ref = f"TS-W{str(user.id).replace('-', '')[:8].upper()}"
    if not db.scalar(select(SimStudent).where(SimStudent.ref == ref)):
        db.add(SimStudent(ref=ref, email=user.email, name=user.name))
        db.flush()
    user.techsnap_student_ref = ref
    db.flush()
    return ref


def course_access(db: Session, user: User, course_code: str) -> Access:
    course = COURSE_BY_CODE.get(course_code)
    if not course:
        return Access(False, "NOT_ENROLLED", "Unknown course")
    ref = user.techsnap_student_ref
    if not ref:
        return Access(False, "NOT_ENROLLED", "You are not enrolled in this course yet.")
    pay = db.scalar(select(SimPayment).where(SimPayment.student_ref == ref, SimPayment.course_code == course_code)
                    .order_by(SimPayment.paid_at.desc()))
    enr = db.scalar(select(SimEnrollment).where(SimEnrollment.student_ref == ref, SimEnrollment.course_code == course_code))
    ps, asx = (pay.status if pay else None), (enr.access_status if enr else None)
    if enr and enr.access_status == "active":
        return Access(True, "OK", "Access granted", ps, asx)
    if enr and enr.access_status == "expired":
        return Access(False, "ACCESS_EXPIRED", "Your access to this course has expired.", ps, asx)
    if not pay and not enr:
        return Access(False, "NOT_ENROLLED", "You are not enrolled in this course yet.", ps, asx)
    if ps == "pending":
        return Access(False, "PAYMENT_PENDING", "Your payment is still being confirmed.", ps, asx)
    if ps == "failed":
        return Access(False, "PAYMENT_FAILED", "Your payment did not go through.", ps, asx)
    # payment succeeded (or free) but access flag was never granted: the classic sync inconsistency
    return Access(False, "ACCESS_NOT_GRANTED", "We couldn't confirm your course access.", ps, asx)
