"""Verify the browser-facing Phase 7 flow through the Vite API proxy."""

import asyncio
import os
import uuid

import httpx
from sqlalchemy import delete, select, update

from app.bookings.models import Booking
from app.catalog.models import Seat
from app.db import SessionFactory, engine
from app.jobs.models import Job
from app.payments.models import PaymentAttempt, PaymentEvent
from app.showtimes.models import ShowSeat
from scripts.seed import LOAD_TEST_SHOWTIME_ID

FRONTEND_URL = os.getenv("CINEMASEAT_PUBLIC_URL", "http://localhost:5173")


async def seat_id_for(label: str) -> uuid.UUID:
    async with SessionFactory() as session:
        seat_id = await session.scalar(
            select(Seat.id)
            .join(ShowSeat, ShowSeat.seat_id == Seat.id)
            .where(
                ShowSeat.showtime_id == LOAD_TEST_SHOWTIME_ID,
                Seat.row_label == label[0],
                Seat.seat_number == int(label[1:]),
            )
        )
    if seat_id is None:
        raise RuntimeError(f"Seeded seat {label} was not found")
    return seat_id


async def reset_seat(seat_id: uuid.UUID) -> None:
    async with SessionFactory.begin() as session:
        bookings = (
            await session.execute(
                select(Booking.id, Booking.booking_ref).where(
                    Booking.showtime_id == LOAD_TEST_SHOWTIME_ID,
                    Booking.seat_id == seat_id,
                )
            )
        ).all()
        booking_ids = [row.id for row in bookings]
        booking_refs = [row.booking_ref for row in bookings]
        attempt_ids = (
            (
                await session.scalars(
                    select(PaymentAttempt.id).where(PaymentAttempt.booking_id.in_(booking_ids))
                )
            ).all()
            if booking_ids
            else []
        )
        if attempt_ids:
            await session.execute(
                delete(Job).where(
                    Job.payload["payment_attempt_id"]
                    .as_string()
                    .in_([str(item) for item in attempt_ids])
                )
            )
        if booking_refs:
            await session.execute(
                delete(PaymentEvent).where(PaymentEvent.booking_ref.in_(booking_refs))
            )
        await session.execute(
            update(ShowSeat)
            .where(
                ShowSeat.showtime_id == LOAD_TEST_SHOWTIME_ID,
                ShowSeat.seat_id == seat_id,
            )
            .values(status="AVAILABLE", held_until=None, booking_id=None)
        )
        if booking_ids:
            await session.execute(delete(Booking).where(Booking.id.in_(booking_ids)))


async def post_hold(client: httpx.AsyncClient, seat_id: uuid.UUID) -> httpx.Response:
    return await client.post(
        f"/api/v1/showtimes/{LOAD_TEST_SHOWTIME_ID}/holds",
        json={"seat_id": str(seat_id)},
    )


async def wait_for_confirmation(
    client: httpx.AsyncClient,
    booking_id: str,
    timeout_seconds: float = 12,
) -> dict:
    deadline = asyncio.get_running_loop().time() + timeout_seconds
    latest: dict = {}
    while asyncio.get_running_loop().time() < deadline:
        response = await client.get(f"/api/v1/bookings/{booking_id}")
        response.raise_for_status()
        latest = response.json()
        if latest["status"] == "CONFIRMED":
            return latest
        await asyncio.sleep(0.4)
    raise RuntimeError(f"Booking did not confirm; last response was {latest}")


async def run() -> None:
    happy_seat = await seat_id_for("F1")
    contention_seat = await seat_id_for("F2")
    await reset_seat(happy_seat)
    await reset_seat(contention_seat)
    try:
        async with httpx.AsyncClient(base_url=FRONTEND_URL, timeout=10) as client:
            root = await client.get("/")
            movies = await client.get("/api/v1/movies")
            seat_map = await client.get(f"/api/v1/showtimes/{LOAD_TEST_SHOWTIME_ID}/seats")
            assert root.status_code == 200 and 'id="root"' in root.text
            assert movies.status_code == 200 and len(movies.json()["movies"]) == 3
            assert seat_map.status_code == 200

            contenders = await asyncio.gather(
                post_hold(client, contention_seat),
                post_hold(client, contention_seat),
            )
            assert sorted(response.status_code for response in contenders) == [201, 409]
            loser = next(response for response in contenders if response.status_code == 409)
            assert loser.json()["error"]["code"] == "SEAT_UNAVAILABLE"

            held = await post_hold(client, happy_seat)
            held.raise_for_status()
            booking_id = held.json()["booking_id"]
            sent = await client.post(
                f"/api/v1/bookings/{booking_id}/otp/send",
                json={"phone": "01712345678"},
            )
            sent.raise_for_status()
            verified = await client.post(
                f"/api/v1/bookings/{booking_id}/otp/verify",
                json={"code": "123456"},
            )
            verified.raise_for_status()
            payment = await client.post(f"/api/v1/bookings/{booking_id}/pay")
            assert payment.status_code == 202
            confirmed = await wait_for_confirmation(client, booking_id)
            assert confirmed["seat_label"] == "F1"

            confirmation_route = await client.get(f"/confirmation/{booking_id}")
            assert confirmation_route.status_code == 200
        print(
            "Phase 7 proxy flow passed: catalog, seat map, contention, hold, OTP, "
            "asynchronous payment, confirmation, and SPA route fallback."
        )
    finally:
        await reset_seat(happy_seat)
        await reset_seat(contention_seat)
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(run())
