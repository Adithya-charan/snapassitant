"""SIMULATED Techsnap platform data. Replace with a real PlatformAdapter later."""
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin


class SimStudent(Base, IdMixin):
    __tablename__ = "sim_students"

    ref: Mapped[str] = mapped_column(String(64), unique=True)
    email: Mapped[str] = mapped_column(String(255), index=True)
    name: Mapped[str] = mapped_column(String(120))
    email_verified: Mapped[bool] = mapped_column(default=True)


class SimPayment(Base, IdMixin):
    __tablename__ = "sim_payments"

    student_ref: Mapped[str] = mapped_column(ForeignKey("sim_students.ref"), index=True)
    course_code: Mapped[str] = mapped_column(String(64))
    amount_inr: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16))  # success|pending|failed
    paid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SimEnrollment(Base, IdMixin):
    __tablename__ = "sim_enrollments"

    student_ref: Mapped[str] = mapped_column(ForeignKey("sim_students.ref"), index=True)
    course_code: Mapped[str] = mapped_column(String(64))
    access_status: Mapped[str] = mapped_column(String(16))  # active|not_granted|expired
