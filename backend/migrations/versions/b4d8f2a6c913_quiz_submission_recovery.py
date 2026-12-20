"""quiz submission recovery: durable submissions (idempotency key, answer snapshot, hash), append-only audit log, one open attempt per test

Additive and reversible. Existing attempts keep working: every new column is nullable (or has a server default).

Revision ID: b4d8f2a6c913
Revises: a7c3e91d5b20
"""
from alembic import op
import sqlalchemy as sa

revision = "b4d8f2a6c913"
down_revision = "a7c3e91d5b20"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("test_attempts", sa.Column("idempotency_key", sa.String(64), nullable=True))
    op.add_column("test_attempts", sa.Column("answers_snapshot", sa.JSON(), nullable=True))
    op.add_column("test_attempts", sa.Column("answers_hash", sa.String(64), nullable=True))
    op.add_column("test_attempts", sa.Column("stage", sa.String(24), nullable=True))
    op.add_column("test_attempts", sa.Column("failure_code", sa.String(40), nullable=True))
    op.add_column("test_attempts", sa.Column("recovery_lock_until", sa.DateTime(timezone=True), nullable=True))
    op.add_column("test_attempts", sa.Column("recovery_count", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("test_attempts", sa.Column("fault", sa.String(40), nullable=True))
    # the database refuses a second open attempt for the same student and test (also under a race between two tabs)
    op.create_index("uq_test_attempt_one_open", "test_attempts", ["user_id", "test_code"], unique=True,
                    postgresql_where=sa.text("status = 'in_progress'"))
    op.create_table(
        "quiz_submission_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("seq", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("attempt_id", sa.Uuid(), sa.ForeignKey("test_attempts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("event", sa.String(40), nullable=False),
        sa.Column("actor", sa.String(16), nullable=False),
        sa.Column("detail", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_quiz_submission_events_seq", "quiz_submission_events", ["seq"])
    op.create_index("ix_quiz_submission_events_attempt_id", "quiz_submission_events", ["attempt_id"])
    op.create_index("ix_quiz_submission_events_event", "quiz_submission_events", ["event"])


def downgrade() -> None:
    op.drop_table("quiz_submission_events")
    op.drop_index("uq_test_attempt_one_open", table_name="test_attempts")
    for c in ("fault", "recovery_count", "recovery_lock_until", "failure_code", "stage", "answers_hash", "answers_snapshot", "idempotency_key"):
        op.drop_column("test_attempts", c)
