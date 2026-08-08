import asyncio
import uuid
from datetime import datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text, update

from app.bookings.cleanup import cleanup_expired_holds
from app.bookings.expiration import (
    callback_has_valid_hold,
    require_hold_for_otp,
    require_hold_for_payment,
)
from app.bookings.models import Booking
from app.common.cache import invalidate_seat_maps
from app.common.enums import BookingStatus
from app.common.errors import ApiError
from app.config import get_settings
from app.db import SessionFactory
from app.main import app
from app.showtimes.models import ShowSeat
from app.worker import run_cleanup_cycle
from scripts.seed import LOAD_TEST_SHOWTIME_ID
from tests.integration.test_catalog_and_holds import reset_seat, seat_id_for

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def create_hold(seat_id: uuid.UUID) -> dict:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            f"/api/v1/showtimes/{LOAD_TEST_SHOWTIME_ID}/holds",
            json={"seat_id": str(seat_id)},
        )
    assert response.status_code == 201
    return response.json()


async def expire_rows(
    seat_id: uuid.UUID,
    booking_id: uuid.UUID,
    booking_status: BookingStatus | None = None,
) -> None:
    async with SessionFactory.begin() as session:
        await session.execute(
            text(
                """
                UPDATE show_seats
                SET held_until = now() - interval '1 second'
                WHERE showtime_id = :showtime_id AND seat_id = :seat_id
                """
            ),
            {"showtime_id": LOAD_TEST_SHOWTIME_ID, "seat_id": seat_id},
        )
        values: dict = {"hold_expires_at": datetime(2000, 1, 1, tzinfo=timezone.utc)}
        if booking_status is not None:
            values["status"] = booking_status.value
        await session.execute(update(Booking).where(Booking.id == booking_id).values(**values))
    await invalidate_seat_maps((LOAD_TEST_SHOWTIME_ID,))


async def test_cleanup_releases_expired_hold_and_expires_booking() -> None:
    seat_id = await seat_id_for("B1")
    await reset_seat(seat_id)
    try:
        held = await create_hold(seat_id)
        booking_id = uuid.UUID(held["booking_id"])
        await expire_rows(seat_id, booking_id)

        async with SessionFactory() as session:
            result = await cleanup_expired_holds(session)
        assert result.released_seats >= 1
        assert result.expired_bookings >= 1

        async with SessionFactory() as session:
            show_seat = await session.scalar(
                select(ShowSeat).where(
                    ShowSeat.showtime_id == LOAD_TEST_SHOWTIME_ID,
                    ShowSeat.seat_id == seat_id,
                )
            )
            booking_status = await session.scalar(
                select(Booking.status).where(Booking.id == booking_id)
            )
        assert show_seat is not None
        assert show_seat.status == "AVAILABLE"
        assert show_seat.held_until is None
        assert show_seat.booking_id is None
        assert booking_status == BookingStatus.EXPIRED.value
    finally:
        await reset_seat(seat_id)


async def test_cleanup_never_releases_booked_seat() -> None:
    seat_id = await seat_id_for("B2")
    await reset_seat(seat_id)
    try:
        held = await create_hold(seat_id)
        booking_id = uuid.UUID(held["booking_id"])
        async with SessionFactory.begin() as session:
            await session.execute(
                update(ShowSeat)
                .where(
                    ShowSeat.showtime_id == LOAD_TEST_SHOWTIME_ID,
                    ShowSeat.seat_id == seat_id,
                )
                .values(
                    status="BOOKED",
                    held_until=datetime(2000, 1, 1, tzinfo=timezone.utc),
                )
            )
            await session.execute(
                update(Booking)
                .where(Booking.id == booking_id)
                .values(status=BookingStatus.CONFIRMED.value)
            )

        async with SessionFactory() as session:
            await cleanup_expired_holds(session)

        async with SessionFactory() as session:
            show_seat = await session.scalar(
                select(ShowSeat).where(
                    ShowSeat.showtime_id == LOAD_TEST_SHOWTIME_ID,
                    ShowSeat.seat_id == seat_id,
                )
            )
            booking_status = await session.scalar(
                select(Booking.status).where(Booking.id == booking_id)
            )
        assert show_seat is not None
        assert show_seat.status == "BOOKED"
        assert show_seat.booking_id == booking_id
        assert booking_status == BookingStatus.CONFIRMED.value
    finally:
        await reset_seat(seat_id)


async def test_worker_cycle_runs_expiration_cleanup() -> None:
    seat_id = await seat_id_for("B6")
    await reset_seat(seat_id)
    try:
        held = await create_hold(seat_id)
        booking_id = uuid.UUID(held["booking_id"])
        await expire_rows(seat_id, booking_id)

        await run_cleanup_cycle()

        async with SessionFactory() as session:
            show_seat_status = await session.scalar(
                select(ShowSeat.status).where(
                    ShowSeat.showtime_id == LOAD_TEST_SHOWTIME_ID,
                    ShowSeat.seat_id == seat_id,
                )
            )
            booking_status = await session.scalar(
                select(Booking.status).where(Booking.id == booking_id)
            )
        assert show_seat_status == "AVAILABLE"
        assert booking_status == BookingStatus.EXPIRED.value
    finally:
        await reset_seat(seat_id)


@pytest.mark.parametrize(
    ("seat_label", "booking_status", "guard"),
    [
        ("B3", BookingStatus.HELD, require_hold_for_otp),
        ("B4", BookingStatus.OTP_VERIFIED, require_hold_for_payment),
    ],
)
async def test_expired_booking_cannot_continue_otp_or_payment(
    seat_label: str,
    booking_status: BookingStatus,
    guard,
) -> None:
    seat_id = await seat_id_for(seat_label)
    await reset_seat(seat_id)
    try:
        held = await create_hold(seat_id)
        booking_id = uuid.UUID(held["booking_id"])
        await expire_rows(seat_id, booking_id, booking_status)

        async with SessionFactory.begin() as session:
            booking = await session.get(Booking, booking_id)
            assert booking is not None
            with pytest.raises(ApiError) as error:
                await guard(session, booking)
        assert error.value.status_code == 409
        assert error.value.code == "BOOKING_EXPIRED"
    finally:
        await reset_seat(seat_id)


async def test_booking_poll_lazily_persists_expiration() -> None:
    seat_id = await seat_id_for("C1")
    await reset_seat(seat_id)
    transport = ASGITransport(app=app)
    try:
        held = await create_hold(seat_id)
        booking_id = uuid.UUID(held["booking_id"])
        await expire_rows(seat_id, booking_id)

        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get(f"/api/v1/bookings/{booking_id}")
        assert response.status_code == 200
        assert response.json()["status"] == BookingStatus.EXPIRED.value

        async with SessionFactory() as session:
            show_seat_status = await session.scalar(
                select(ShowSeat.status).where(
                    ShowSeat.showtime_id == LOAD_TEST_SHOWTIME_ID,
                    ShowSeat.seat_id == seat_id,
                )
            )
        assert show_seat_status == "AVAILABLE"
    finally:
        await reset_seat(seat_id)


async def test_callback_guard_rejects_and_persists_late_expiration() -> None:
    seat_id = await seat_id_for("C2")
    await reset_seat(seat_id)
    try:
        held = await create_hold(seat_id)
        booking_id = uuid.UUID(held["booking_id"])
        await expire_rows(seat_id, booking_id, BookingStatus.PAYMENT_PENDING)

        async with SessionFactory.begin() as session:
            booking = await session.get(Booking, booking_id)
            assert booking is not None
            assert not await callback_has_valid_hold(session, booking)

        async with SessionFactory() as session:
            booking_status = await session.scalar(
                select(Booking.status).where(Booking.id == booking_id)
            )
            show_seat_status = await session.scalar(
                select(ShowSeat.status).where(
                    ShowSeat.showtime_id == LOAD_TEST_SHOWTIME_ID,
                    ShowSeat.seat_id == seat_id,
                )
            )
        assert booking_status == BookingStatus.EXPIRED.value
        assert show_seat_status == "AVAILABLE"
    finally:
        await reset_seat(seat_id)


async def test_scenario_b_with_twenty_second_ttl(monkeypatch) -> None:
    seat_id = await seat_id_for("B5")
    await reset_seat(seat_id)
    settings = get_settings()
    monkeypatch.setattr(settings, "hold_ttl_seconds", 20)
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            first = await client.post(
                f"/api/v1/showtimes/{LOAD_TEST_SHOWTIME_ID}/holds",
                json={"seat_id": str(seat_id)},
            )
            assert first.status_code == 201
            first_body = first.json()
            server_time = datetime.fromisoformat(first_body["server_time"].replace("Z", "+00:00"))
            expires_at = datetime.fromisoformat(first_body["expires_at"].replace("Z", "+00:00"))
            assert 19.9 <= (expires_at - server_time).total_seconds() <= 20.1

            await asyncio.sleep(20.25)
            seat_map = (await client.get(f"/api/v1/showtimes/{LOAD_TEST_SHOWTIME_ID}/seats")).json()
            target = next(seat for seat in seat_map["seats"] if seat["seat_id"] == str(seat_id))
            assert target["status"] == "AVAILABLE"

            second = await client.post(
                f"/api/v1/showtimes/{LOAD_TEST_SHOWTIME_ID}/holds",
                json={"seat_id": str(seat_id)},
            )
            assert second.status_code == 201
            assert second.json()["booking_id"] != first_body["booking_id"]
    finally:
        await reset_seat(seat_id)
