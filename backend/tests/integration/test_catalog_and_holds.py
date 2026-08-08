import asyncio
import uuid
from collections import Counter

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, text, update

from app.bookings.models import Booking
from app.catalog.models import Seat
from app.common.cache import invalidate_seat_maps
from app.db import SessionFactory, engine
from app.main import app
from app.showtimes.models import ShowSeat
from scripts.seed import LOAD_TEST_SHOWTIME_ID

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def seat_id_for(label: str) -> uuid.UUID:
    row_label = label[0]
    seat_number = int(label[1:])
    async with SessionFactory() as session:
        seat_id = await session.scalar(
            select(Seat.id)
            .join(ShowSeat, ShowSeat.seat_id == Seat.id)
            .where(
                ShowSeat.showtime_id == LOAD_TEST_SHOWTIME_ID,
                Seat.row_label == row_label,
                Seat.seat_number == seat_number,
            )
        )
    assert seat_id is not None
    return seat_id


async def reset_seat(seat_id: uuid.UUID) -> None:
    async with SessionFactory.begin() as session:
        await session.execute(
            update(ShowSeat)
            .where(
                ShowSeat.showtime_id == LOAD_TEST_SHOWTIME_ID,
                ShowSeat.seat_id == seat_id,
            )
            .values(
                status="AVAILABLE",
                held_until=None,
                booking_id=None,
                updated_at=func.now(),
            )
        )
        await session.execute(
            text(
                """
                DELETE FROM bookings
                WHERE showtime_id = :showtime_id AND seat_id = :seat_id
                """
            ),
            {"showtime_id": LOAD_TEST_SHOWTIME_ID, "seat_id": seat_id},
        )
    await invalidate_seat_maps((LOAD_TEST_SHOWTIME_ID,))


async def post_holds(seat_id: uuid.UUID, request_count: int) -> list:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        return await asyncio.gather(
            *(
                client.post(
                    f"/api/v1/showtimes/{LOAD_TEST_SHOWTIME_ID}/holds",
                    json={"seat_id": str(seat_id)},
                )
                for _ in range(request_count)
            )
        )


async def assert_one_database_owner(seat_id: uuid.UUID, booking_id: str) -> None:
    async with SessionFactory() as session:
        show_seat = (
            await session.execute(
                select(ShowSeat.status, ShowSeat.booking_id).where(
                    ShowSeat.showtime_id == LOAD_TEST_SHOWTIME_ID,
                    ShowSeat.seat_id == seat_id,
                )
            )
        ).one()
        booking_count = await session.scalar(
            select(func.count())
            .select_from(Booking)
            .where(
                Booking.showtime_id == LOAD_TEST_SHOWTIME_ID,
                Booking.seat_id == seat_id,
            )
        )
    assert show_seat.status == "HELD"
    assert str(show_seat.booking_id) == booking_id
    assert booking_count == 1


async def test_catalog_showtimes_and_seat_map_contract() -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        movies_response = await client.get("/api/v1/movies")
        assert movies_response.status_code == 200
        movies = movies_response.json()["movies"]
        assert len(movies) == 3

        movie_id = next(movie["id"] for movie in movies if movie["title"] == "Dune: Part Two")
        showtimes_response = await client.get(f"/api/v1/movies/{movie_id}/showtimes")
        assert showtimes_response.status_code == 200
        assert len(showtimes_response.json()["showtimes"]) == 2

        seat_map_response = await client.get(f"/api/v1/showtimes/{LOAD_TEST_SHOWTIME_ID}/seats")
        assert seat_map_response.status_code == 200
        seat_map = seat_map_response.json()
        assert seat_map["server_time"]
        assert len(seat_map["seats"]) == 72
        f12 = next(seat for seat in seat_map["seats"] if seat["label"] == "F12")
        assert f12.keys() >= {
            "seat_id",
            "label",
            "price_minor",
            "currency",
            "status",
            "held_until",
        }
        assert f12["price_minor"] == 45000
        assert f12["currency"] == "BDT"


async def test_expired_held_row_is_returned_as_available() -> None:
    seat_id = await seat_id_for("A4")
    await reset_seat(seat_id)
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                f"/api/v1/showtimes/{LOAD_TEST_SHOWTIME_ID}/holds",
                json={"seat_id": str(seat_id)},
            )
            assert response.status_code == 201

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

            seat_map = (await client.get(f"/api/v1/showtimes/{LOAD_TEST_SHOWTIME_ID}/seats")).json()
            target = next(seat for seat in seat_map["seats"] if seat["seat_id"] == str(seat_id))
            assert target["status"] == "AVAILABLE"
            assert target["held_until"] is None
    finally:
        await reset_seat(seat_id)


async def test_two_concurrent_buyers_produce_one_winner() -> None:
    seat_id = await seat_id_for("A1")
    await reset_seat(seat_id)
    try:
        responses = await post_holds(seat_id, 2)
        statuses = Counter(response.status_code for response in responses)
        assert statuses == Counter({201: 1, 409: 1})
        loser = next(response for response in responses if response.status_code == 409)
        assert loser.json()["error"]["code"] == "SEAT_UNAVAILABLE"
        winner = next(response for response in responses if response.status_code == 201)
        await assert_one_database_owner(seat_id, winner.json()["booking_id"])
    finally:
        await reset_seat(seat_id)


async def test_expired_hold_is_atomically_reclaimed_by_a_new_booking() -> None:
    seat_id = await seat_id_for("A5")
    await reset_seat(seat_id)
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            first = await client.post(
                f"/api/v1/showtimes/{LOAD_TEST_SHOWTIME_ID}/holds",
                json={"seat_id": str(seat_id)},
            )
            assert first.status_code == 201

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

            second = await client.post(
                f"/api/v1/showtimes/{LOAD_TEST_SHOWTIME_ID}/holds",
                json={"seat_id": str(seat_id)},
            )
            assert second.status_code == 201
            assert second.json()["booking_id"] != first.json()["booking_id"]

            async with SessionFactory() as session:
                current_owner = await session.scalar(
                    select(ShowSeat.booking_id).where(
                        ShowSeat.showtime_id == LOAD_TEST_SHOWTIME_ID,
                        ShowSeat.seat_id == seat_id,
                    )
                )
                historical_bookings = await session.scalar(
                    select(func.count())
                    .select_from(Booking)
                    .where(
                        Booking.showtime_id == LOAD_TEST_SHOWTIME_ID,
                        Booking.seat_id == seat_id,
                    )
                )
            assert str(current_owner) == second.json()["booking_id"]
            assert historical_bookings == 2
    finally:
        await reset_seat(seat_id)


async def test_one_hundred_concurrent_buyers_never_oversell() -> None:
    seat_id = await seat_id_for("A2")
    await reset_seat(seat_id)
    try:
        responses = await post_holds(seat_id, 100)
        statuses = Counter(response.status_code for response in responses)
        assert statuses == Counter({409: 99, 201: 1})
        winner = next(response for response in responses if response.status_code == 201)
        await assert_one_database_owner(seat_id, winner.json()["booking_id"])
    finally:
        await reset_seat(seat_id)


async def test_client_cannot_control_price_and_booking_can_be_polled() -> None:
    seat_id = await seat_id_for("A3")
    await reset_seat(seat_id)
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            tampered = await client.post(
                f"/api/v1/showtimes/{LOAD_TEST_SHOWTIME_ID}/holds",
                json={"seat_id": str(seat_id), "price_minor": 1, "currency": "USD"},
            )
            assert tampered.status_code == 422
            assert tampered.json()["error"]["code"] == "VALIDATION_ERROR"

            held = await client.post(
                f"/api/v1/showtimes/{LOAD_TEST_SHOWTIME_ID}/holds",
                json={"seat_id": str(seat_id)},
            )
            assert held.status_code == 201
            body = held.json()
            assert body["amount_minor"] == 45000
            assert body["currency"] == "BDT"
            assert body["server_time"]
            assert body["expires_at"]

            booking = await client.get(f"/api/v1/bookings/{body['booking_id']}")
            assert booking.status_code == 200
            assert booking.json()["booking_ref"] == body["booking_ref"]
            assert booking.json()["amount_minor"] == 45000
    finally:
        await reset_seat(seat_id)


async def test_not_found_errors_are_consistent() -> None:
    missing = uuid.uuid4()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        responses = [
            await client.get(f"/api/v1/movies/{missing}/showtimes"),
            await client.get(f"/api/v1/showtimes/{missing}/seats"),
            await client.post(
                f"/api/v1/showtimes/{LOAD_TEST_SHOWTIME_ID}/holds",
                json={"seat_id": str(missing)},
            ),
            await client.get(f"/api/v1/bookings/{missing}"),
        ]
    assert [response.status_code for response in responses] == [404, 404, 404, 404]
    assert all("error" in response.json() for response in responses)


async def test_concurrency_database_is_postgresql() -> None:
    assert engine.dialect.name == "postgresql"
    assert engine.url.drivername == "postgresql+asyncpg"
    async with SessionFactory() as session:
        version = await session.scalar(text("SELECT version()"))
    assert version is not None and version.startswith("PostgreSQL")
