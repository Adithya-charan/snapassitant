import uuid

from sqlalchemy import JSON, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, IdMixin, TimestampMixin

ROLES = ("student", "agent", "admin")


class User(Base, IdMixin, TimestampMixin):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16), default="student", index=True)
    language_pref: Mapped[str] = mapped_column(String(8), default="en")
    # Link to the (simulated, for now) Techsnap platform student record.
    techsnap_student_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_active: Mapped[bool] = mapped_column(default=True)
    # Assistant settings: chosen model-router provider id (None = system default) and diagnostics consent.
    model_pref: Mapped[str | None] = mapped_column(String(32), nullable=True)
    diagnostics_consent: Mapped[bool] = mapped_column(default=False)

    agent: Mapped["Agent | None"] = relationship(back_populates="user", uselist=False)


class Agent(Base, IdMixin, TimestampMixin):
    __tablename__ = "agents"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    display_name: Mapped[str] = mapped_column(String(120))
    skills: Mapped[list[str]] = mapped_column(JSON, default=list)
    max_concurrent: Mapped[int] = mapped_column(default=2)

    user: Mapped[User] = relationship(back_populates="agent")
