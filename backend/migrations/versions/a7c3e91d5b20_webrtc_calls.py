"""webrtc voice calls: extend calls, add call_events

Revision ID: a7c3e91d5b20
Revises: face146a17a0
"""
from alembic import op
import sqlalchemy as sa

revision = "a7c3e91d5b20"
down_revision = "face146a17a0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("calls", "status", existing_type=sa.String(16), type_=sa.String(24), existing_nullable=False)
    op.add_column("calls", sa.Column("transport", sa.String(12), nullable=False, server_default="livekit"))
    op.add_column("calls", sa.Column("initiated_by", sa.String(8), nullable=True))
    op.add_column("calls", sa.Column("student_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True))
    op.add_column("calls", sa.Column("admin_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True))
    for c in ("state_at", "accepted_at", "connected_at"):
        op.add_column("calls", sa.Column(c, sa.DateTime(timezone=True), nullable=True))
    op.add_column("calls", sa.Column("failure_reason", sa.String(48), nullable=True))
    op.add_column("calls", sa.Column("duration_s", sa.Integer(), nullable=True))
    op.create_table(
        "call_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("call_id", sa.Uuid(), sa.ForeignKey("calls.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("actor_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("actor_role", sa.String(10), nullable=False),
        sa.Column("event", sa.String(32), nullable=False),
        sa.Column("from_state", sa.String(24), nullable=True),
        sa.Column("to_state", sa.String(24), nullable=True),
        sa.Column("detail", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("call_events")
    for c in ("duration_s", "failure_reason", "connected_at", "accepted_at", "state_at", "admin_user_id", "student_id", "initiated_by", "transport"):
        op.drop_column("calls", c)
    op.alter_column("calls", "status", existing_type=sa.String(24), type_=sa.String(16), existing_nullable=False)
