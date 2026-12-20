"""State for the Techsnap-inspired demo website (SIMULATED platform: not Techsnap's real systems)."""
import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, BigInteger, DateTime, ForeignKey, Identity, Index, Integer, String, Text, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TimestampMixin


class UserItem(Base, IdMixin, TimestampMixin):
    """Generic per-user marker: event registration, job save/apply, roadmap follow, prep progress, lesson progress."""
    __tablename__ = "user_items"
    __table_args__ = (UniqueConstraint("user_id", "kind", "ref", name="uq_user_item"),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    ref: Mapped[str] = mapped_column(String(120))
    data: Mapped[dict] = mapped_column(JSON, default=dict)


class CommunityPost(Base, IdMixin, TimestampMixin):
    __tablename__ = "community_posts"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("community_posts.id", ondelete="CASCADE"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(160), default="")
    body: Mapped[str] = mapped_column(Text)
    tag: Mapped[str] = mapped_column(String(32), default="general")
    likes: Mapped[int] = mapped_column(Integer, default=0)


class PostLike(Base, IdMixin):
    __tablename__ = "post_likes"
    __table_args__ = (UniqueConstraint("user_id", "post_id", name="uq_post_like"),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    post_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("community_posts.id", ondelete="CASCADE"))


class TestAttempt(Base, IdMixin, TimestampMixin):
    """Mock-test attempt. Submission is a two-step server process (requested -> graded) so a stuck
    submission is a real, observable state.

    Recovery support (see docs/QUIZ_RECOVERY.md): when a submission is accepted the student's answers are frozen into
    `answers_snapshot` with a SHA-256 `answers_hash` and the request's `idempotency_key`. Nothing ever rewrites the snapshot,
    so a failed grading transaction can be repaired from it without asking the student to answer again."""
    __tablename__ = "test_attempts"
    __test__ = False  # not a pytest class
    # at most ONE open attempt per student and test: the database itself refuses a duplicate attempt, even under a race
    __table_args__ = (Index("uq_test_attempt_one_open", "user_id", "test_code", unique=True, postgresql_where=text("status = 'in_progress'")),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    test_code: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="in_progress")  # in_progress|submitting|submitted|failed
    answers: Mapped[dict] = mapped_column(JSON, default=dict)
    score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total: Mapped[int | None] = mapped_column(Integer, nullable=True)
    submit_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    simulated: Mapped[bool] = mapped_column(default=False)  # True only for Developer Mode fixtures
    # --- durable submission + recovery (all nullable: attempts created before this feature keep working)
    idempotency_key: Mapped[str | None] = mapped_column(String(64), nullable=True)     # key of the ACCEPTED submit request
    answers_snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)         # the submitted answers, frozen at acceptance
    answers_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)        # sha256 of the canonical snapshot
    stage: Mapped[str | None] = mapped_column(String(24), nullable=True)               # accepted | grading | graded | grading_failed
    failure_code: Mapped[str | None] = mapped_column(String(40), nullable=True)        # DB_TRANSACTION | SCORE_INVALID | GRADING_ERROR
    recovery_lock_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # TEMPORARY hold; always expires
    recovery_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    fault: Mapped[str | None] = mapped_column(String(40), nullable=True)               # Developer Mode only: armed controlled fault


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class QuizSubmissionEvent(Base, IdMixin):
    """Append-only audit trail of one quiz attempt's submission: what the student asked for, what the server did, every failure,
    every recovery step. Rows are only ever inserted (never updated or deleted by the application), so the original submission and
    its history survive any recovery. `seq` gives a strict order even inside one transaction."""
    __tablename__ = "quiz_submission_events"

    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=False), index=True)
    attempt_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("test_attempts.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    event: Mapped[str] = mapped_column(String(40), index=True)
    actor: Mapped[str] = mapped_column(String(16))          # student | client | server | grader | resolveiq | staff
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)


class ResumeJob(Base, IdMixin, TimestampMixin):
    __tablename__ = "resume_jobs"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(16), default="queued")  # queued|processing|done|failed
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=1)
    simulated: Mapped[bool] = mapped_column(default=False)
