import asyncio
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select, update

from app.bookings.models import Booking
from app.common.enums import BookingStatus, JobStatus, PaymentStatus
from app.config import get_settings
from app.db import SessionFactory
from app.jobs.models import Job
from app.jobs.service import claim_next_job, recover_stale_jobs, schedule_job_retry
from app.main import app
from app.payments.gateway import ChargeAccepted, PaymentGatewayError
from app.payments.models import PaymentAttempt
from app.payments.worker import process_next_job
from app.showtimes.models import ShowSeat
from tests.integration.test_catalog_and_holds import reset_seat, seat_id_for
from tests.integration.test_expiration import create_hold, expire_rows

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def make_verified_booking(seat_label: str) -> tuple[uuid.UUID, uuid.UUID]:
    seat_id = await seat_id_for(seat_label)
    await reset_seat(seat_id)
    held = await create_hold(seat_id)
    booking_id = uuid.UUID(held["booking_id"])
    async with SessionFactory.begin() as session:
        await session.execute(
            update(Booking)
            .where(Booking.id == booking_id)
            .values(
                status=BookingStatus.OTP_VERIFIED.value,
                otp_verified_at=func.now(),
            )
        )
    return seat_id, booking_id


async def remove_payment_jobs(booking_id: uuid.UUID) -> None:
    async with SessionFactory.begin() as session:
        attempt_ids = (
            await session.scalars(
                select(PaymentAttempt.id).where(PaymentAttempt.booking_id == booking_id)
            )
        ).all()
        if attempt_ids:
            await session.execute(
                delete(Job).where(
                    Job.payload["payment_attempt_id"]
                    .as_string()
                    .in_([str(attempt_id) for attempt_id in attempt_ids])
                )
            )


async def cleanup_payment_test(seat_id: uuid.UUID, booking_id: uuid.UUID) -> None:
    await remove_payment_jobs(booking_id)
    await reset_seat(seat_id)


async def pay(client: AsyncClient, booking_id: uuid.UUID):
    return await client.post(f"/api/v1/bookings/{booking_id}/pay")


async def payment_job(payment_attempt_id: uuid.UUID) -> Job:
    async with SessionFactory() as session:
        job = await session.scalar(
            select(Job).where(
                Job.payload["payment_attempt_id"].as_string() == str(payment_attempt_id)
            )
        )
    assert job is not None
    return job


async def test_pay_rejects_unverified_booking() -> None:
    seat_id = await seat_id_for("E1")
    await reset_seat(seat_id)
    transport = ASGITransport(app=app)
    held = await create_hold(seat_id)
    booking_id = uuid.UUID(held["booking_id"])
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await pay(client, booking_id)
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "INVALID_BOOKING_STATE"
    finally:
        await cleanup_payment_test(seat_id, booking_id)


async def test_pay_rejects_expired_booking() -> None:
    seat_id, booking_id = await make_verified_booking("E2")
    transport = ASGITransport(app=app)
    try:
        await expire_rows(seat_id, booking_id, BookingStatus.OTP_VERIFIED)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await pay(client, booking_id)
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "BOOKING_EXPIRED"
    finally:
        await cleanup_payment_test(seat_id, booking_id)


async def test_pay_rejects_booking_that_no_longer_owns_seat() -> None:
    seat_id, booking_id = await make_verified_booking("E3")
    transport = ASGITransport(app=app)
    try:
        async with SessionFactory.begin() as session:
            await session.execute(
                update(ShowSeat)
                .where(ShowSeat.booking_id == booking_id)
                .values(status="AVAILABLE", held_until=None, booking_id=None)
            )
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await pay(client, booking_id)
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "BOOKING_EXPIRED"
    finally:
        await cleanup_payment_test(seat_id, booking_id)


async def test_pay_rejects_terminal_booking() -> None:
    seat_id, booking_id = await make_verified_booking("E4")
    transport = ASGITransport(app=app)
    try:
        async with SessionFactory.begin() as session:
            await session.execute(
                update(ShowSeat).where(ShowSeat.booking_id == booking_id).values(status="BOOKED")
            )
            await session.execute(
                update(Booking)
                .where(Booking.id == booking_id)
                .values(status=BookingStatus.CONFIRMED.value)
            )
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await pay(client, booking_id)
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "INVALID_BOOKING_STATE"
    finally:
        await cleanup_payment_test(seat_id, booking_id)


async def test_pay_is_fast_authoritative_transactional_and_not_duplicated() -> None:
    seat_id, booking_id = await make_verified_booking("E5")
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            started = time.perf_counter()
            response = await pay(client, booking_id)
            elapsed = time.perf_counter() - started
            duplicate = await pay(client, booking_id)
        assert response.status_code == 202
        assert elapsed < 1.0
        body = response.json()
        assert body["status"] == BookingStatus.PAYMENT_PENDING.value
        assert body["amount_minor"] == 45000
        assert body["currency"] == "BDT"
        assert duplicate.status_code == 409
        assert duplicate.json()["error"]["code"] == "PAYMENT_ALREADY_INITIATED"

        payment_attempt_id = uuid.UUID(body["payment_attempt_id"])
        async with SessionFactory() as session:
            attempt_count = await session.scalar(
                select(func.count())
                .select_from(PaymentAttempt)
                .where(PaymentAttempt.booking_id == booking_id)
            )
            booking_status = await session.scalar(
                select(Booking.status).where(Booking.id == booking_id)
            )
        job = await payment_job(payment_attempt_id)
        assert attempt_count == 1
        assert booking_status == BookingStatus.PAYMENT_PENDING.value
        assert job.status == JobStatus.PENDING.value
        assert job.attempts == 0
    finally:
        await cleanup_payment_test(seat_id, booking_id)


@dataclass
class SuccessfulGateway:
    calls: list[dict] = field(default_factory=list)

    async def charge(self, **payload) -> ChargeAccepted:
        self.calls.append(payload)
        return ChargeAccepted(payment_id="pay_phase5_success", status="PENDING")


async def test_worker_persists_gateway_payment_id() -> None:
    seat_id, booking_id = await make_verified_booking("E6")
    transport = ASGITransport(app=app)
    gateway = SuccessfulGateway()
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await pay(client, booking_id)
        payment_attempt_id = uuid.UUID(response.json()["payment_attempt_id"])

        assert await process_next_job(gateway, "worker-success")

        async with SessionFactory() as session:
            attempt = await session.get(PaymentAttempt, payment_attempt_id)
        job = await payment_job(payment_attempt_id)
        assert attempt is not None
        assert attempt.gateway_payment_id == "pay_phase5_success"
        assert attempt.status == PaymentStatus.PENDING.value
        assert job.status == JobStatus.DONE.value
        assert job.attempts == 1
        assert gateway.calls == [
            {
                "amount_minor": 45000,
                "currency": "BDT",
                "booking_ref": response.json()["booking_ref"],
                "payment_ref": response.json()["payment_ref"],
            }
        ]
    finally:
        await cleanup_payment_test(seat_id, booking_id)


class TimeoutGateway:
    async def charge(self, **payload) -> ChargeAccepted:
        raise PaymentGatewayError("CHARGE_TIMEOUT", retryable=True)


async def test_charge_timeout_is_retried_and_remains_inspectable() -> None:
    seat_id, booking_id = await make_verified_booking("E7")
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await pay(client, booking_id)
            payment_attempt_id = uuid.UUID(response.json()["payment_attempt_id"])
            assert await process_next_job(TimeoutGateway(), "worker-timeout")
            details = await client.get(f"/api/v1/bookings/{booking_id}/payment")

        assert details.status_code == 200
        body = details.json()
        assert body["payment_status"] == PaymentStatus.PENDING.value
        assert body["job_status"] == JobStatus.PENDING.value
        assert body["attempts"] == 1
        assert body["last_error"] == "CHARGE_TIMEOUT"

        async with SessionFactory.begin() as session:
            await session.execute(
                update(Job)
                .where(Job.payload["payment_attempt_id"].as_string() == str(payment_attempt_id))
                .values(next_attempt_at=func.now())
            )
        assert await process_next_job(TimeoutGateway(), "worker-timeout")
        job = await payment_job(payment_attempt_id)
        assert job.status == JobStatus.PENDING.value
        assert job.attempts == 2
        assert job.last_error == "CHARGE_TIMEOUT"
        assert 4.5 <= (job.next_attempt_at - job.updated_at).total_seconds() <= 5.5
    finally:
        await cleanup_payment_test(seat_id, booking_id)


async def test_multiple_workers_cannot_claim_same_job() -> None:
    seat_id, booking_id = await make_verified_booking("E8")
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await pay(client, booking_id)
        payment_attempt_id = uuid.UUID(response.json()["payment_attempt_id"])

        claims = await asyncio.gather(
            claim_next_job("worker-a"),
            claim_next_job("worker-b"),
        )
        winners = [claim for claim in claims if claim is not None]
        assert len(winners) == 1
        assert winners[0].payload["payment_attempt_id"] == str(payment_attempt_id)

        retry = await schedule_job_retry(
            winners[0].id,
            winners[0].worker_id,
            "test cleanup",
        )
        assert retry.will_retry
    finally:
        await cleanup_payment_test(seat_id, booking_id)


async def test_stale_running_job_is_recovered() -> None:
    seat_id, booking_id = await make_verified_booking("E9")
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await pay(client, booking_id)
        payment_attempt_id = uuid.UUID(response.json()["payment_attempt_id"])
        claimed = await claim_next_job("crashed-worker")
        assert claimed is not None

        async with SessionFactory.begin() as session:
            await session.execute(
                update(Job)
                .where(Job.id == claimed.id)
                .values(locked_at=datetime(2000, 1, 1, tzinfo=timezone.utc))
            )
        assert await recover_stale_jobs(stale_after_seconds=1) == 1

        job = await payment_job(payment_attempt_id)
        assert job.status == JobStatus.PENDING.value
        assert job.locked_at is None
        assert job.locked_by is None
        assert job.last_error == "Recovered stale worker lease."
    finally:
        await cleanup_payment_test(seat_id, booking_id)


async def test_retry_attempts_are_capped_and_job_becomes_failed() -> None:
    seat_id, booking_id = await make_verified_booking("E10")
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await pay(client, booking_id)
        payment_attempt_id = uuid.UUID(response.json()["payment_attempt_id"])
        claimed = await claim_next_job("worker-last-attempt")
        assert claimed is not None

        async with SessionFactory.begin() as session:
            await session.execute(
                update(Job)
                .where(Job.id == claimed.id)
                .values(attempts=get_settings().job_max_attempts)
            )
        result = await schedule_job_retry(
            claimed.id,
            claimed.worker_id,
            "CHARGE_TIMEOUT",
        )
        assert not result.will_retry
        assert result.attempts == get_settings().job_max_attempts

        job = await payment_job(payment_attempt_id)
        assert job.status == JobStatus.FAILED.value
        assert job.locked_at is None
        assert job.locked_by is None
        assert job.last_error == "CHARGE_TIMEOUT"
    finally:
        await cleanup_payment_test(seat_id, booking_id)
