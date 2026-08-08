import logging
import uuid
from datetime import datetime

from sqlalchemy import and_, case, func, literal, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.bookings.models import Booking
from app.catalog.models import Seat
from app.common.cache import invalidate_seat_maps
from app.common.enums import BookingStatus, SeatStatus
from app.common.errors import ApiError
from app.config import get_settings
from app.showtimes.models import ShowSeat, Showtime
from app.showtimes.schemas import HoldResponse, SeatMapItem, SeatMapResponse

logger = logging.getLogger("cinemaseat.holds")


def logical_seat_state(
    status: SeatStatus | str,
    held_until: datetime | None,
    server_time: datetime,
) -> tuple[SeatStatus, datetime | None]:
    normalized = SeatStatus(status)
    if normalized == SeatStatus.HELD and held_until is not None and held_until <= server_time:
        return SeatStatus.AVAILABLE, None
    return normalized, held_until


async def get_seat_map(session: AsyncSession, showtime_id: uuid.UUID) -> SeatMapResponse:
    showtime_exists = await session.scalar(select(Showtime.id).where(Showtime.id == showtime_id))
    if showtime_exists is None:
        raise ApiError(404, "SHOWTIME_NOT_FOUND", "The requested showtime does not exist.")

    server_time = await session.scalar(select(func.now()))
    assert server_time is not None
    expired = and_(
        ShowSeat.status == SeatStatus.HELD.value,
        ShowSeat.held_until <= func.now(),
    )
    effective_status = case(
        (expired, SeatStatus.AVAILABLE.value),
        else_=ShowSeat.status,
    ).label("status")
    effective_held_until = case(
        (expired, None),
        else_=ShowSeat.held_until,
    ).label("held_until")
    statement = (
        select(
            Seat.id.label("seat_id"),
            Seat.row_label,
            Seat.seat_number,
            ShowSeat.price_minor,
            ShowSeat.currency,
            effective_status,
            effective_held_until,
        )
        .join(Seat, Seat.id == ShowSeat.seat_id)
        .where(ShowSeat.showtime_id == showtime_id)
        .order_by(Seat.row_label, Seat.seat_number)
    )
    rows = (await session.execute(statement)).all()
    return SeatMapResponse(
        showtime_id=showtime_id,
        server_time=server_time,
        seats=[
            SeatMapItem(
                seat_id=row.seat_id,
                label=f"{row.row_label}{row.seat_number}",
                row_label=row.row_label,
                seat_number=row.seat_number,
                price_minor=row.price_minor,
                currency=row.currency,
                status=SeatStatus(row.status),
                held_until=row.held_until,
            )
            for row in rows
        ],
    )


async def create_hold(
    session: AsyncSession,
    showtime_id: uuid.UUID,
    seat_id: uuid.UUID,
) -> HoldResponse:
    settings = get_settings()
    booking_id = uuid.uuid4()
    booking_ref = f"bk_{booking_id.hex}"
    expires_expression = func.now() + literal(settings.hold_ttl_seconds) * text(
        "INTERVAL '1 second'"
    )

    async with session.begin():
        statement = (
            update(ShowSeat)
            .where(
                ShowSeat.showtime_id == showtime_id,
                ShowSeat.seat_id == seat_id,
                or_(
                    ShowSeat.status == SeatStatus.AVAILABLE.value,
                    and_(
                        ShowSeat.status == SeatStatus.HELD.value,
                        ShowSeat.held_until <= func.now(),
                    ),
                ),
            )
            .values(
                status=SeatStatus.HELD.value,
                held_until=expires_expression,
                booking_id=booking_id,
                updated_at=func.now(),
            )
            .returning(
                ShowSeat.price_minor,
                ShowSeat.currency,
                ShowSeat.held_until,
                func.now().label("server_time"),
            )
        )
        claimed_row = (await session.execute(statement)).one_or_none()
        if claimed_row is None:
            showtime_exists = await session.scalar(
                select(Showtime.id).where(Showtime.id == showtime_id)
            )
            if showtime_exists is None:
                raise ApiError(
                    404,
                    "SHOWTIME_NOT_FOUND",
                    "The requested showtime does not exist.",
                )
            seat_exists = await session.scalar(
                select(ShowSeat.id).where(
                    ShowSeat.showtime_id == showtime_id,
                    ShowSeat.seat_id == seat_id,
                )
            )
            if seat_exists is None:
                raise ApiError(
                    404,
                    "SEAT_NOT_FOUND",
                    "The requested seat does not exist for this showtime.",
                )
            logger.info(
                "seat_hold_rejected",
                extra={
                    "event": "seat_hold_rejected",
                    "showtime_id": str(showtime_id),
                    "seat_id": str(seat_id),
                    "reason": "SEAT_UNAVAILABLE",
                },
            )
            raise ApiError(
                409,
                "SEAT_UNAVAILABLE",
                "The selected seat is no longer available.",
            )

        price_minor, currency, held_until, server_time = claimed_row

        session.add(
            Booking(
                id=booking_id,
                booking_ref=booking_ref,
                showtime_id=showtime_id,
                seat_id=seat_id,
                status=BookingStatus.HELD.value,
                hold_expires_at=held_until,
            )
        )

    await invalidate_seat_maps((showtime_id,))
    logger.info(
        "seat_hold_created",
        extra={
            "event": "seat_hold_created",
            "booking_id": str(booking_id),
            "booking_ref": booking_ref,
            "showtime_id": str(showtime_id),
            "seat_id": str(seat_id),
            "expires_at": held_until.isoformat(),
        },
    )
    return HoldResponse(
        booking_id=booking_id,
        booking_ref=booking_ref,
        showtime_id=showtime_id,
        seat_id=seat_id,
        status=BookingStatus.HELD.value,
        amount_minor=price_minor,
        currency=currency,
        server_time=server_time,
        expires_at=held_until,
    )
