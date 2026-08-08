import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bookings.expiration import expire_booking_if_needed
from app.bookings.models import Booking
from app.bookings.schemas import BookingResponse
from app.catalog.models import Seat
from app.common.cache import invalidate_seat_maps
from app.common.enums import BookingStatus
from app.common.errors import ApiError
from app.showtimes.models import ShowSeat


async def get_booking(session: AsyncSession, booking_id: uuid.UUID) -> BookingResponse:
    expired_showtime_id: uuid.UUID | None = None
    async with session.begin():
        booking = await session.scalar(
            select(Booking).where(Booking.id == booking_id).with_for_update()
        )
        if booking is None:
            raise ApiError(404, "BOOKING_NOT_FOUND", "The requested booking does not exist.")
        if await expire_booking_if_needed(session, booking):
            expired_showtime_id = booking.showtime_id

    if expired_showtime_id is not None:
        await invalidate_seat_maps((expired_showtime_id,))

    statement = (
        select(
            Booking.id.label("booking_id"),
            Booking.booking_ref,
            Booking.showtime_id,
            Booking.seat_id,
            Booking.status,
            Booking.phone,
            Booking.hold_expires_at,
            Booking.otp_verified_at,
            Seat.row_label,
            Seat.seat_number,
            ShowSeat.price_minor.label("amount_minor"),
            ShowSeat.currency,
            func.now().label("server_time"),
        )
        .join(Seat, Seat.id == Booking.seat_id)
        .join(
            ShowSeat,
            (ShowSeat.showtime_id == Booking.showtime_id) & (ShowSeat.seat_id == Booking.seat_id),
        )
        .where(Booking.id == booking_id)
    )
    row = (await session.execute(statement)).one_or_none()
    assert row is not None
    return BookingResponse(
        booking_id=row.booking_id,
        booking_ref=row.booking_ref,
        showtime_id=row.showtime_id,
        seat_id=row.seat_id,
        seat_label=f"{row.row_label}{row.seat_number}",
        status=BookingStatus(row.status),
        phone=row.phone,
        amount_minor=row.amount_minor,
        currency=row.currency,
        hold_expires_at=row.hold_expires_at,
        otp_verified_at=row.otp_verified_at,
        server_time=row.server_time,
    )
