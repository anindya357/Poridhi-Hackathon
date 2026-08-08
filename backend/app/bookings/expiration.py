import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.bookings.models import Booking
from app.bookings.state_machine import EXPIRABLE_BOOKING_STATUSES, transition_booking
from app.common.enums import BookingStatus, SeatStatus
from app.common.errors import ApiError
from app.showtimes.models import ShowSeat


@dataclass(frozen=True)
class ActiveHold:
    show_seat_id: uuid.UUID
    server_time: datetime
    held_until: datetime
    price_minor: int
    currency: str


async def database_now(session: AsyncSession) -> datetime:
    server_time = await session.scalar(select(func.now()))
    assert server_time is not None
    return server_time


async def release_booking_seat_if_expired(
    session: AsyncSession,
    booking_id: uuid.UUID,
    server_time: datetime,
) -> bool:
    released_id = await session.scalar(
        update(ShowSeat)
        .where(
            ShowSeat.booking_id == booking_id,
            ShowSeat.status == SeatStatus.HELD.value,
            ShowSeat.held_until <= server_time,
        )
        .values(
            status=SeatStatus.AVAILABLE.value,
            held_until=None,
            booking_id=None,
            updated_at=func.now(),
        )
        .returning(ShowSeat.id)
    )
    return released_id is not None


async def expire_booking_if_needed(
    session: AsyncSession,
    booking: Booking,
    server_time: datetime | None = None,
) -> bool:
    """Lazily expire one booking using database time and release only its stale hold."""
    now = server_time or await database_now(session)
    current = BookingStatus(booking.status)
    if current not in EXPIRABLE_BOOKING_STATUSES or booking.hold_expires_at > now:
        return False

    await release_booking_seat_if_expired(session, booking.id, now)
    transition_booking(booking, BookingStatus.EXPIRED)
    return True


async def require_active_hold(
    session: AsyncSession,
    booking: Booking,
    allowed_states: frozenset[BookingStatus],
    action: str,
) -> ActiveHold:
    """Shared lazy-expiry gate for OTP and payment operations."""
    now = await database_now(session)
    current = BookingStatus(booking.status)
    if current == BookingStatus.EXPIRED or (
        current in EXPIRABLE_BOOKING_STATUSES and booking.hold_expires_at <= now
    ):
        raise ApiError(
            409,
            "BOOKING_EXPIRED",
            f"The booking expired before {action} could continue.",
        )

    if current not in allowed_states:
        raise ApiError(
            409,
            "INVALID_BOOKING_STATE",
            f"Booking state {current.value} does not allow {action}.",
            {"status": current.value},
        )

    show_seat = (
        await session.execute(
            select(ShowSeat)
            .where(
                ShowSeat.showtime_id == booking.showtime_id,
                ShowSeat.seat_id == booking.seat_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    owns_active_hold = (
        show_seat is not None
        and show_seat.status == SeatStatus.HELD.value
        and show_seat.booking_id == booking.id
        and show_seat.held_until is not None
        and show_seat.held_until > now
    )
    if not owns_active_hold:
        raise ApiError(
            409,
            "BOOKING_EXPIRED",
            f"The booking no longer owns an active seat hold for {action}.",
        )
    assert show_seat is not None
    assert show_seat.held_until is not None

    return ActiveHold(
        show_seat_id=show_seat.id,
        server_time=now,
        held_until=show_seat.held_until,
        price_minor=show_seat.price_minor,
        currency=show_seat.currency,
    )


async def require_hold_for_otp(session: AsyncSession, booking: Booking) -> ActiveHold:
    return await require_active_hold(
        session,
        booking,
        frozenset({BookingStatus.HELD}),
        "OTP verification",
    )


async def require_hold_for_payment(session: AsyncSession, booking: Booking) -> ActiveHold:
    return await require_active_hold(
        session,
        booking,
        frozenset({BookingStatus.OTP_VERIFIED}),
        "payment",
    )


async def callback_has_valid_hold(session: AsyncSession, booking: Booking) -> bool:
    """Callback gate: false means a success must refund instead of booking the seat."""
    now = await database_now(session)
    if await expire_booking_if_needed(session, booking, now):
        return False
    show_seat_id = await session.scalar(
        select(ShowSeat.id)
        .where(
            ShowSeat.showtime_id == booking.showtime_id,
            ShowSeat.seat_id == booking.seat_id,
            ShowSeat.status == SeatStatus.HELD.value,
            ShowSeat.booking_id == booking.id,
            ShowSeat.held_until > now,
        )
        .with_for_update()
    )
    return show_seat_id is not None
