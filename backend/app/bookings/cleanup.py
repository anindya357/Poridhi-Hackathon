from dataclasses import dataclass

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.bookings.models import Booking
from app.bookings.state_machine import EXPIRABLE_BOOKING_STATUSES
from app.common.cache import invalidate_seat_maps
from app.common.enums import BookingStatus, SeatStatus
from app.showtimes.models import ShowSeat


@dataclass(frozen=True)
class CleanupResult:
    released_seats: int
    expired_bookings: int


async def cleanup_expired_holds(session: AsyncSession) -> CleanupResult:
    """Release stale HELD rows and expire eligible bookings in one transaction."""
    async with session.begin():
        expired_holds = (
            await session.execute(
                select(ShowSeat.id, ShowSeat.booking_id, ShowSeat.showtime_id)
                .where(
                    ShowSeat.status == SeatStatus.HELD.value,
                    ShowSeat.held_until <= func.now(),
                )
                .with_for_update(skip_locked=True)
            )
        ).all()
        released_ids = [row.id for row in expired_holds]
        released_booking_ids = [row.booking_id for row in expired_holds if row.booking_id]
        released_showtime_ids = {row.showtime_id for row in expired_holds}
        if released_ids:
            await session.execute(
                update(ShowSeat)
                .where(ShowSeat.id.in_(released_ids))
                .values(
                    status=SeatStatus.AVAILABLE.value,
                    held_until=None,
                    booking_id=None,
                    updated_at=func.now(),
                )
            )

        expirable_values = [status.value for status in EXPIRABLE_BOOKING_STATUSES]
        expired_booking_ids = (
            await session.scalars(
                update(Booking)
                .where(
                    Booking.status.in_(expirable_values),
                    or_(
                        Booking.hold_expires_at <= func.now(),
                        Booking.id.in_(released_booking_ids),
                    ),
                )
                .values(status=BookingStatus.EXPIRED.value, updated_at=func.now())
                .returning(Booking.id)
            )
        ).all()

    await invalidate_seat_maps(released_showtime_ids)
    return CleanupResult(
        released_seats=len(released_ids),
        expired_bookings=len(expired_booking_ids),
    )
