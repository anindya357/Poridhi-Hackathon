"""Add payment uniqueness and recoverable job leases.

Revision ID: 0004_payment_job_leases
Revises: 0003_otp_delivery_state
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_payment_job_leases"
down_revision: str | None = "0003_otp_delivery_state"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("jobs", sa.Column("locked_by", sa.String(length=120), nullable=True))
    op.create_check_constraint(
        op.f("ck_jobs_lock_consistent"),
        "jobs",
        "(status = 'RUNNING' AND locked_at IS NOT NULL AND locked_by IS NOT NULL) OR "
        "(status <> 'RUNNING' AND locked_at IS NULL AND locked_by IS NULL)",
    )
    op.create_index(
        "ix_jobs_stale_running",
        "jobs",
        ["locked_at"],
        unique=False,
        postgresql_where=sa.text("status = 'RUNNING'"),
    )
    op.drop_index("ix_payment_attempts_booking_id", table_name="payment_attempts")
    op.create_index(
        "ix_payment_attempts_booking_id",
        "payment_attempts",
        ["booking_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_payment_attempts_booking_id", table_name="payment_attempts")
    op.create_index(
        "ix_payment_attempts_booking_id",
        "payment_attempts",
        ["booking_id"],
        unique=False,
    )
    op.drop_index(
        "ix_jobs_stale_running",
        table_name="jobs",
        postgresql_where=sa.text("status = 'RUNNING'"),
    )
    op.drop_constraint(op.f("ck_jobs_lock_consistent"), "jobs", type_="check")
    op.drop_column("jobs", "locked_by")
    op.drop_column("jobs", "locked_at")
