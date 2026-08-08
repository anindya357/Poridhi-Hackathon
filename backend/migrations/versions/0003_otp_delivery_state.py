"""Track OTP gateway delivery state.

Revision ID: 0003_otp_delivery_state
Revises: 0002_deferred_booking_fk
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_otp_delivery_state"
down_revision: str | None = "0002_deferred_booking_fk"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "otp_challenges",
        sa.Column(
            "send_status",
            sa.String(length=20),
            server_default=sa.text("'PENDING'"),
            nullable=False,
        ),
    )
    op.add_column("otp_challenges", sa.Column("last_error", sa.Text(), nullable=True))
    op.add_column(
        "otp_challenges",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        op.f("ck_otp_challenges_send_status_valid"),
        "otp_challenges",
        "send_status IN ('PENDING', 'SENT', 'FAILED')",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_otp_challenges_send_status_valid"),
        "otp_challenges",
        type_="check",
    )
    op.drop_column("otp_challenges", "updated_at")
    op.drop_column("otp_challenges", "last_error")
    op.drop_column("otp_challenges", "send_status")
