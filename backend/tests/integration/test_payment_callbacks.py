import hashlib
import hmac
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select, update

from app.bookings.models import Booking
from app.common.enums import BookingStatus, JobStatus, JobType, PaymentStatus, SeatStatus
from app.config import get_settings
from app.db import SessionFactory
from app.jobs.models import Job
from app.jobs.service import claim_next_job
from app.main import app
from app.payments.gateway import PaymentGatewayError, RefundAccepted
from app.payments.models import PaymentAttempt, PaymentEvent
from app.payments.worker import persist_charge_accepted, process_next_job
from app.showtimes.models import ShowSeat
from tests.integration.test_expiration import create_hold, expire_rows
from tests.integration.test_payments import (
    cleanup_payment_test,
    make_verified_booking,
    pay,
)

pytestmark = pytest.mark.asyncio(loop_scope="session")


def callback_payload(
    booking_ref: str,
    *,
    status: str = "SUCCEEDED",
    event_id: str | None = None,
    payment_id: str | None = None,
) -> dict:
    return {
        "event_id": event_id or f"evt_{uuid.uuid4().hex}",
        "payment_id": payment_id or f"pay_{uuid.uuid4().hex}",
        "booking_ref": booking_ref,
        "status": status,
        "amount": 45000,
        "currency": "BDT",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


async def start_payment(seat_label: str) -> tuple[uuid.UUID, uuid.UUID, dict]:
    seat_id, booking_id = await make_verified_booking(seat_label)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await pay(client, booking_id)
    assert response.status_code == 202
    return seat_id, booking_id, response.json()


async def post_callback(payload: dict):
    raw_body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    signature = hmac.new(
        get_settings().gateway_secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post(
            "/api/v1/payments/callback",
            content=raw_body,
            headers={
                "Content-Type": "application/json",
                "X-Signature": signature,
                "X-Gateway-Event": str(payload.get("event_id", "")),
            },
        )


async def cleanup_callback_test(
    seat_id: uuid.UUID,
    booking_id: uuid.UUID,
    booking_ref: str,
) -> None:
    async with SessionFactory.begin() as session:
        await session.execute(delete(PaymentEvent).where(PaymentEvent.booking_ref == booking_ref))
    await cleanup_payment_test(seat_id, booking_id)


async def test_callback_payload_is_strictly_validated() -> None:
    response = await post_callback(
        {
            "event_id": "evt_bad",
            "payment_id": "pay_bad",
            "booking_ref": "bk_bad",
            "status": "MAYBE",
            "amount": -1,
            "currency": "bdt",
            "timestamp": "not-a-date",
            "unexpected": True,
        }
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_callback_rejects_missing_or_invalid_signature() -> None:
    payload = callback_payload("bk_signature_test")
    raw_body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        missing = await client.post(
            "/api/v1/payments/callback",
            content=raw_body,
            headers={"Content-Type": "application/json"},
        )
        invalid = await client.post(
            "/api/v1/payments/callback",
            content=raw_body,
            headers={"Content-Type": "application/json", "X-Signature": "invalid"},
        )
    assert missing.status_code == 401
    assert missing.json()["error"]["code"] == "INVALID_GATEWAY_SIGNATURE"
    assert invalid.status_code == 401
    assert invalid.json()["error"]["code"] == "INVALID_GATEWAY_SIGNATURE"


async def test_success_callback_confirms_once_and_duplicates_return_200() -> None:
    seat_id, booking_id, payment = await start_payment("F1")
    payload = callback_payload(payment["booking_ref"])
    try:
        first = await post_callback(payload)
        duplicate = await post_callback(payload)
        another_delivery = await post_callback({**payload, "event_id": f"evt_{uuid.uuid4().hex}"})

        assert first.status_code == 200
        assert first.json()["action"] == "booking_confirmed"
        assert duplicate.status_code == 200
        assert duplicate.json() == {
            "received": True,
            "duplicate": True,
            "action": "duplicate",
        }
        assert another_delivery.status_code == 200
        assert another_delivery.json()["action"] == "success_already_processed"

        async with SessionFactory() as session:
            booking = await session.get(Booking, booking_id)
            attempt = await session.scalar(
                select(PaymentAttempt).where(PaymentAttempt.booking_id == booking_id)
            )
            show_seat = await session.scalar(
                select(ShowSeat).where(ShowSeat.booking_id == booking_id)
            )
            event_count = await session.scalar(
                select(func.count())
                .select_from(PaymentEvent)
                .where(PaymentEvent.booking_ref == payment["booking_ref"])
            )
        assert booking is not None and booking.status == BookingStatus.CONFIRMED.value
        assert attempt is not None and attempt.status == PaymentStatus.SUCCEEDED.value
        assert attempt.gateway_payment_id == payload["payment_id"]
        assert show_seat is not None and show_seat.status == SeatStatus.BOOKED.value
        assert event_count == 2
    finally:
        await cleanup_callback_test(seat_id, booking_id, payment["booking_ref"])


async def test_failed_callback_never_confirms_seat() -> None:
    seat_id, booking_id, payment = await start_payment("F2")
    payload = callback_payload(payment["booking_ref"], status="FAILED")
    try:
        response = await post_callback(payload)
        assert response.status_code == 200
        assert response.json()["action"] == "payment_failed"

        async with SessionFactory() as session:
            booking = await session.get(Booking, booking_id)
            attempt = await session.scalar(
                select(PaymentAttempt).where(PaymentAttempt.booking_id == booking_id)
            )
            show_seat = await session.scalar(
                select(ShowSeat).where(ShowSeat.booking_id == booking_id)
            )
        assert booking is not None and booking.status == BookingStatus.PAYMENT_FAILED.value
        assert attempt is not None and attempt.status == PaymentStatus.FAILED.value
        assert show_seat is not None and show_seat.status == SeatStatus.HELD.value
    finally:
        await cleanup_callback_test(seat_id, booking_id, payment["booking_ref"])


async def test_race_callback_before_charge_response_is_not_overwritten() -> None:
    seat_id, booking_id, payment = await start_payment("F3")
    claimed = await claim_next_job("race-worker")
    assert claimed is not None
    payload = callback_payload(payment["booking_ref"], payment_id="pay_race_callback")
    try:
        callback = await post_callback(payload)
        assert callback.status_code == 200
        assert callback.json()["action"] == "booking_confirmed"

        from app.payments.worker import load_charge_work

        work = await load_charge_work(claimed)
        await persist_charge_accepted(claimed, work, "pay_race_callback")

        async with SessionFactory() as session:
            attempt = await session.scalar(
                select(PaymentAttempt).where(PaymentAttempt.booking_id == booking_id)
            )
        assert attempt is not None
        assert attempt.status == PaymentStatus.SUCCEEDED.value
        assert attempt.gateway_payment_id == "pay_race_callback"
    finally:
        await cleanup_callback_test(seat_id, booking_id, payment["booking_ref"])


async def test_late_success_never_steals_seat_and_enqueues_one_refund() -> None:
    seat_id, booking_id, payment = await start_payment("F4")
    second_booking_id: uuid.UUID | None = None
    payload = callback_payload(payment["booking_ref"], payment_id="pay_late_success")
    try:
        await expire_rows(seat_id, booking_id, BookingStatus.PAYMENT_PENDING)
        second = await create_hold(seat_id)
        second_booking_id = uuid.UUID(second["booking_id"])

        first = await post_callback(payload)
        second_event = await post_callback({**payload, "event_id": f"evt_{uuid.uuid4().hex}"})
        assert first.status_code == 200
        assert first.json()["action"] == "refund_enqueued"
        assert second_event.status_code == 200
        assert second_event.json()["action"] == "success_already_processed"

        async with SessionFactory() as session:
            booking = await session.get(Booking, booking_id)
            show_seat = await session.scalar(
                select(ShowSeat).where(
                    ShowSeat.showtime_id == second["showtime_id"],
                    ShowSeat.seat_id == seat_id,
                )
            )
            refund_jobs = await session.scalar(
                select(func.count())
                .select_from(Job)
                .where(
                    Job.type == JobType.REFUND.value,
                    Job.payload["payment_attempt_id"].as_string() == payment["payment_attempt_id"],
                )
            )
        assert booking is not None and booking.status == BookingStatus.REFUND_PENDING.value
        assert show_seat is not None
        assert show_seat.booking_id == second_booking_id
        assert show_seat.status == SeatStatus.HELD.value
        assert refund_jobs == 1
    finally:
        await cleanup_callback_test(seat_id, booking_id, payment["booking_ref"])


@dataclass
class SuccessfulRefundGateway:
    calls: list[dict] = field(default_factory=list)

    async def refund(self, **payload) -> RefundAccepted:
        self.calls.append(payload)
        return RefundAccepted(payment_id=payload["payment_id"], status="PENDING")


class TimeoutRefundGateway:
    async def refund(self, **payload) -> RefundAccepted:
        raise PaymentGatewayError("REFUND_TIMEOUT", retryable=True)


async def prepare_refund(label: str):
    seat_id, booking_id, payment = await start_payment(label)
    await expire_rows(seat_id, booking_id, BookingStatus.PAYMENT_PENDING)
    async with SessionFactory.begin() as session:
        await session.execute(
            update(Job)
            .where(
                Job.type == JobType.CHARGE.value,
                Job.payload["payment_attempt_id"].as_string() == payment["payment_attempt_id"],
            )
            .values(status=JobStatus.DONE.value)
        )
    payload = callback_payload(payment["booking_ref"], payment_id=f"pay_refund_{label}")
    response = await post_callback(payload)
    assert response.status_code == 200
    assert response.json()["action"] == "refund_enqueued"
    return seat_id, booking_id, payment, payload


async def test_refund_worker_and_refunded_callback_are_idempotent() -> None:
    seat_id, booking_id, payment, succeeded = await prepare_refund("F5")
    gateway = SuccessfulRefundGateway()
    try:
        assert await process_next_job(gateway, "refund-worker")
        refunded = {
            **succeeded,
            "event_id": f"evt_{uuid.uuid4().hex}",
            "status": "REFUNDED",
        }
        first = await post_callback(refunded)
        duplicate = await post_callback(refunded)
        assert first.status_code == 200
        assert first.json()["action"] == "refund_completed"
        assert duplicate.status_code == 200
        assert duplicate.json()["duplicate"] is True

        async with SessionFactory() as session:
            booking = await session.get(Booking, booking_id)
            attempt = await session.scalar(
                select(PaymentAttempt).where(PaymentAttempt.booking_id == booking_id)
            )
            refund_job = await session.scalar(
                select(Job).where(
                    Job.type == JobType.REFUND.value,
                    Job.payload["payment_attempt_id"].as_string() == payment["payment_attempt_id"],
                )
            )
        assert booking is not None and booking.status == BookingStatus.REFUNDED.value
        assert attempt is not None and attempt.status == PaymentStatus.REFUNDED.value
        assert refund_job is not None and refund_job.status == JobStatus.DONE.value
        assert gateway.calls == [
            {
                "payment_id": succeeded["payment_id"],
                "payment_ref": payment["payment_ref"],
            }
        ]
    finally:
        await cleanup_callback_test(seat_id, booking_id, payment["booking_ref"])


async def test_refund_timeout_is_retried_without_losing_refund_state() -> None:
    seat_id, booking_id, payment, _ = await prepare_refund("F6")
    try:
        assert await process_next_job(TimeoutRefundGateway(), "refund-timeout-worker")
        async with SessionFactory() as session:
            booking = await session.get(Booking, booking_id)
            attempt = await session.scalar(
                select(PaymentAttempt).where(PaymentAttempt.booking_id == booking_id)
            )
            refund_job = await session.scalar(
                select(Job).where(
                    Job.type == JobType.REFUND.value,
                    Job.payload["payment_attempt_id"].as_string() == payment["payment_attempt_id"],
                )
            )
        assert booking is not None and booking.status == BookingStatus.REFUND_PENDING.value
        assert attempt is not None and attempt.status == PaymentStatus.REFUND_PENDING.value
        assert refund_job is not None and refund_job.status == JobStatus.PENDING.value
        assert refund_job.last_error == "REFUND_TIMEOUT"
    finally:
        await cleanup_callback_test(seat_id, booking_id, payment["booking_ref"])
