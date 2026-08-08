"""Defer the show-seat booking foreign key for atomic claims.

Revision ID: 0002_deferred_booking_fk
Revises: 0001_initial
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002_deferred_booking_fk"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


CONSTRAINT_NAME = "fk_show_seats_booking_id_bookings"


def upgrade() -> None:
    op.drop_constraint(CONSTRAINT_NAME, "show_seats", type_="foreignkey")
    op.create_foreign_key(
        CONSTRAINT_NAME,
        "show_seats",
        "bookings",
        ["booking_id"],
        ["id"],
        ondelete="SET NULL",
        deferrable=True,
        initially="DEFERRED",
    )


def downgrade() -> None:
    op.drop_constraint(CONSTRAINT_NAME, "show_seats", type_="foreignkey")
    op.create_foreign_key(
        CONSTRAINT_NAME,
        "show_seats",
        "bookings",
        ["booking_id"],
        ["id"],
        ondelete="SET NULL",
    )
