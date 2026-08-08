"""Exercise Phase 6 against PostgreSQL and the supplied mock gateway."""

import asyncio
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select, text, update

from app.bookings.models import Booking
from app.catalog.models import Seat
from app.common.enums import BookingStatus, JobStatus, PaymentStatus
from app.db import SessionFactory, engine
from app.jobs.models import Job
from app.main import app
from app.payments.gateway import PaymentGatewayClient
from app.payments.models import PaymentAttempt, PaymentEvent
from app.payments.worker import process_next_job
from app.showtimes.models import ShowSeat
from scripts.seed import LOAD_TEST_SHOWTIME_ID

GATEWAY_URL = "http://localhost:9000"
CALLBACK_URL = "http://host.docker.internal:8010/api/v1/payments/callback"


@dataclass(frozen=True)
class Case:
    name: str
    seat_label: str
    force: str = ""
    deterministic: bool = False


async def reset_seat(seat_id: uuid.UUID) -> None:
    async with SessionFactory.begin() as session:
        booking_refs = (
            await session.scalars(
                select(Booking.booking_ref).where(
                    Booking.showtime_id == LOAD_TEST_SHOWTIME_ID,
                    Booking.seat_id == seat_id,
                )
            )
        ).all()
        attempt_ids = (
            await session.scalars(
                select(PaymentAttempt.id)
                .join(Booking, Booking.id == PaymentAttempt.booking_id)
                .where(
                    Booking.showtime_id == LOAD_TEST_SHOWTIME_ID,
                    Booking.seat_id == seat_id,
                )
            )
        ).all()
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
        await session.execute(
            delete(Booking).where(
                Booking.showtime_id == LOAD_TEST_SHOWTIME_ID,
                Booking.seat_id == seat_id,
            )
        )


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


async def create_payment(case: Case) -> tuple[uuid.UUID, uuid.UUID, dict]:
    seat_id = await seat_id_for(case.seat_label)
    await reset_seat(seat_id)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        held = await client.post(
            f"/api/v1/showtimes/{LOAD_TEST_SHOWTIME_ID}/holds",
            json={"seat_id": str(seat_id)},
        )
        held.raise_for_status()
        booking_id = uuid.UUID(held.json()["booking_id"])
        async with SessionFactory.begin() as session:
            await session.execute(
                update(Booking)
                .where(Booking.id == booking_id)
                .values(
                    status=BookingStatus.OTP_VERIFIED.value,
                    otp_verified_at=func.now(),
                )
            )
        paid = await client.post(f"/api/v1/bookings/{booking_id}/pay")
        paid.raise_for_status()
    return seat_id, booking_id, paid.json()


async def process_charge(case: Case, http_client: httpx.AsyncClient) -> None:
    gateway = PaymentGatewayClient(
        http_client=http_client,
        base_url=GATEWAY_URL,
        callback_url=CALLBACK_URL,
        mock_mode="deterministic" if case.deterministic else "",
        mock_force=case.force,
    )
    if not await process_next_job(gateway, f"phase6-{case.name}"):
        raise RuntimeError(f"No charge job was available for {case.name}")


async def booking_status(booking_id: uuid.UUID) -> str:
    async with SessionFactory() as session:
        status = await session.scalar(select(Booking.status).where(Booking.id == booking_id))
    if status is None:
        raise RuntimeError(f"Booking {booking_id} disappeared")
    return status


async def wait_for_status(
    booking_id: uuid.UUID,
    expected: str,
    timeout_seconds: float = 25,
) -> None:
    deadline = asyncio.get_running_loop().time() + timeout_seconds
    while asyncio.get_running_loop().time() < deadline:
        if await booking_status(booking_id) == expected:
            return
        await asyncio.sleep(0.2)
    actual = await booking_status(booking_id)
    raise RuntimeError(f"Expected {expected} for {booking_id}, got {actual}")


async def expire_hold(booking_id: uuid.UUID) -> None:
    async with SessionFactory.begin() as session:
        await session.execute(
            text(
                """
                UPDATE show_seats
                SET held_until = now() - interval '1 second'
                WHERE booking_id = :booking_id
                """
            ),
            {"booking_id": booking_id},
        )
        await session.execute(
            update(Booking)
            .where(Booking.id == booking_id)
            .values(hold_expires_at=datetime(2000, 1, 1, tzinfo=timezone.utc))
        )


async def run() -> None:
    cases = [
        Case("deterministic", "F7", deterministic=True),
        Case("success", "F8", force="success"),
        Case("failure", "F9", force="fail"),
        Case("duplicate", "F10", force="duplicate"),
        Case("race", "F11", force="race"),
        Case("late-success", "F12", force="success"),
    ]
    created: dict[str, tuple[uuid.UUID, uuid.UUID, dict]] = {}
    timeout = httpx.Timeout(connect=1, read=1, write=1, pool=1)
    try:
        async with httpx.AsyncClient(timeout=timeout) as gateway_http:
            for case in cases:
                created[case.name] = await create_payment(case)
                await process_charge(case, gateway_http)
                if case.name == "late-success":
                    await expire_hold(created[case.name][1])

            await asyncio.gather(
                wait_for_status(created["deterministic"][1], BookingStatus.CONFIRMED.value),
                wait_for_status(created["success"][1], BookingStatus.CONFIRMED.value),
                wait_for_status(created["failure"][1], BookingStatus.PAYMENT_FAILED.value),
                wait_for_status(created["duplicate"][1], BookingStatus.CONFIRMED.value),
                wait_for_status(created["race"][1], BookingStatus.CONFIRMED.value),
                wait_for_status(created["late-success"][1], BookingStatus.REFUND_PENDING.value),
            )

            refund_gateway = PaymentGatewayClient(
                http_client=gateway_http,
                base_url=GATEWAY_URL,
                callback_url=CALLBACK_URL,
                mock_mode="deterministic",
            )
            if not await process_next_job(refund_gateway, "phase6-refund"):
                raise RuntimeError("No refund job was available")
            await wait_for_status(created["late-success"][1], BookingStatus.REFUNDED.value)

            timeout_case = Case("timeout", "F6", force="timeout")
            created[timeout_case.name] = await create_payment(timeout_case)
            timeout_task = asyncio.create_task(process_charge(timeout_case, gateway_http))
            await asyncio.sleep(0.2)
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                health = await client.get("/health")
                seats = await client.get(f"/api/v1/showtimes/{LOAD_TEST_SHOWTIME_ID}/seats")
            assert health.status_code == 200
            assert seats.status_code == 200
            await timeout_task

        duplicate_ref = created["duplicate"][2]["booking_ref"]
        async with httpx.AsyncClient(timeout=5) as client:
            deadline = asyncio.get_running_loop().time() + 25
            delivery_count = 0
            while asyncio.get_running_loop().time() < deadline:
                debug = await client.get(
                    f"{GATEWAY_URL}/debug/deliveries",
                    params={"booking_ref": duplicate_ref},
                )
                delivery_count = debug.json()["count"]
                if delivery_count >= 2:
                    break
                await asyncio.sleep(0.25)

        async with SessionFactory() as session:
            event_count = await session.scalar(
                select(func.count())
                .select_from(PaymentEvent)
                .where(PaymentEvent.booking_ref == duplicate_ref)
            )
            timeout_attempt = await session.scalar(
                select(PaymentAttempt).where(PaymentAttempt.booking_id == created["timeout"][1])
            )
            timeout_job = await session.scalar(
                select(Job).where(
                    Job.payload["payment_attempt_id"].as_string()
                    == created["timeout"][2]["payment_attempt_id"]
                )
            )
        assert delivery_count >= 2
        assert event_count == 1
        assert timeout_attempt is not None
        assert timeout_attempt.status == PaymentStatus.PENDING.value
        assert timeout_job is not None
        assert timeout_job.status == JobStatus.PENDING.value
        assert timeout_job.last_error == "CHARGE_TIMEOUT"
        print(
            "Phase 6 gateway modes passed: deterministic, success, failure, "
            "duplicate, timeout, race, late success, and refund."
        )
    finally:
        for seat_id, _, _ in created.values():
            await reset_seat(seat_id)
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(run())
