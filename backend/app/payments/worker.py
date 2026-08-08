import logging
import uuid
from dataclasses import dataclass

from sqlalchemy import select

from app.bookings.models import Booking
from app.bookings.state_machine import InvalidBookingTransition, transition_booking
from app.common.enums import BookingStatus, JobType, PaymentStatus
from app.db import SessionFactory
from app.jobs.service import (
    ClaimedJob,
    claim_next_job,
    complete_job,
    fail_job,
    schedule_job_retry,
)
from app.payments.gateway import PaymentGatewayClient, PaymentGatewayError
from app.payments.models import PaymentAttempt

logger = logging.getLogger("cinemaseat.payment_worker")


@dataclass(frozen=True)
class ChargeWork:
    payment_attempt_id: uuid.UUID
    payment_ref: str
    booking_ref: str
    amount_minor: int
    currency: str
    already_processed: bool


@dataclass(frozen=True)
class RefundWork:
    payment_attempt_id: uuid.UUID
    payment_ref: str
    gateway_payment_id: str
    already_refunded: bool


async def load_charge_work(claimed: ClaimedJob) -> ChargeWork:
    try:
        payment_attempt_id = uuid.UUID(str(claimed.payload["payment_attempt_id"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise PaymentGatewayError("INVALID_CHARGE_JOB_PAYLOAD", retryable=False) from exc

    async with SessionFactory.begin() as session:
        attempt = await session.scalar(
            select(PaymentAttempt).where(PaymentAttempt.id == payment_attempt_id).with_for_update()
        )
        if attempt is None:
            raise PaymentGatewayError("PAYMENT_ATTEMPT_NOT_FOUND", retryable=False)
        booking = await session.get(Booking, attempt.booking_id)
        if booking is None:
            raise PaymentGatewayError("BOOKING_NOT_FOUND", retryable=False)
        already_processed = attempt.status in {
            PaymentStatus.SUCCEEDED.value,
            PaymentStatus.FAILED.value,
            PaymentStatus.REFUND_PENDING.value,
            PaymentStatus.REFUNDED.value,
        }
        if not already_processed:
            attempt.status = PaymentStatus.PENDING.value
        return ChargeWork(
            payment_attempt_id=attempt.id,
            payment_ref=attempt.payment_ref,
            booking_ref=booking.booking_ref,
            amount_minor=attempt.amount_minor,
            currency=attempt.currency,
            already_processed=already_processed,
        )


async def load_refund_work(claimed: ClaimedJob) -> RefundWork:
    try:
        payment_attempt_id = uuid.UUID(str(claimed.payload["payment_attempt_id"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise PaymentGatewayError("INVALID_REFUND_JOB_PAYLOAD", retryable=False) from exc

    async with SessionFactory.begin() as session:
        attempt = await session.scalar(
            select(PaymentAttempt).where(PaymentAttempt.id == payment_attempt_id).with_for_update()
        )
        if attempt is None:
            raise PaymentGatewayError("PAYMENT_ATTEMPT_NOT_FOUND", retryable=False)
        if attempt.gateway_payment_id is None:
            raise PaymentGatewayError("GATEWAY_PAYMENT_ID_MISSING", retryable=True)
        if attempt.status not in {
            PaymentStatus.REFUND_PENDING.value,
            PaymentStatus.REFUNDED.value,
        }:
            raise PaymentGatewayError("PAYMENT_NOT_REFUNDABLE", retryable=False)
        return RefundWork(
            payment_attempt_id=attempt.id,
            payment_ref=attempt.payment_ref,
            gateway_payment_id=attempt.gateway_payment_id,
            already_refunded=attempt.status == PaymentStatus.REFUNDED.value,
        )


async def persist_charge_accepted(
    claimed: ClaimedJob,
    work: ChargeWork,
    gateway_payment_id: str,
) -> None:
    async with SessionFactory.begin() as session:
        attempt = await session.scalar(
            select(PaymentAttempt)
            .where(PaymentAttempt.id == work.payment_attempt_id)
            .with_for_update()
        )
        if attempt is None:
            raise PaymentGatewayError("PAYMENT_ATTEMPT_NOT_FOUND", retryable=False)
        if attempt.gateway_payment_id not in (None, gateway_payment_id):
            raise PaymentGatewayError("GATEWAY_PAYMENT_ID_MISMATCH", retryable=False)
        attempt.gateway_payment_id = gateway_payment_id
        if attempt.status in {
            PaymentStatus.CREATED.value,
            PaymentStatus.PENDING.value,
        }:
            attempt.status = PaymentStatus.PENDING.value
    if not await complete_job(claimed.id, claimed.worker_id):
        raise RuntimeError(f"Worker lost the lease for job {claimed.id}")


async def mark_nonretryable_failure(work: ChargeWork, error: str) -> None:
    async with SessionFactory.begin() as session:
        attempt = await session.scalar(
            select(PaymentAttempt)
            .where(PaymentAttempt.id == work.payment_attempt_id)
            .with_for_update()
        )
        if attempt is None:
            return
        attempt.status = PaymentStatus.FAILED.value
        booking = await session.scalar(
            select(Booking).where(Booking.id == attempt.booking_id).with_for_update()
        )
        if booking is not None:
            try:
                transition_booking(booking, BookingStatus.PAYMENT_FAILED)
            except InvalidBookingTransition:
                logger.warning(
                    "payment_failure_state_unchanged",
                    extra={
                        "event": "payment_failure_state_unchanged",
                        "booking_id": str(booking.id),
                        "status": booking.status,
                        "error_code": error,
                    },
                )


async def mark_refunded(work: RefundWork) -> None:
    async with SessionFactory.begin() as session:
        attempt = await session.scalar(
            select(PaymentAttempt)
            .where(PaymentAttempt.id == work.payment_attempt_id)
            .with_for_update()
        )
        if attempt is None:
            return
        attempt.status = PaymentStatus.REFUNDED.value
        booking = await session.scalar(
            select(Booking).where(Booking.id == attempt.booking_id).with_for_update()
        )
        if booking is not None:
            transition_booking(booking, BookingStatus.REFUNDED)


async def process_refund_job(
    claimed: ClaimedJob,
    gateway: PaymentGatewayClient,
) -> None:
    work: RefundWork | None = None
    try:
        work = await load_refund_work(claimed)
        if work.already_refunded:
            await complete_job(claimed.id, claimed.worker_id)
            logger.info(
                "refund_already_completed",
                extra={"event": "refund_already_completed", "job_id": str(claimed.id)},
            )
            return
        logger.info(
            "refund_requested",
            extra={
                "event": "refund_requested",
                "payment_attempt_id": str(work.payment_attempt_id),
                "attempt": claimed.attempts,
            },
        )
        accepted = await gateway.refund(
            payment_id=work.gateway_payment_id,
            payment_ref=work.payment_ref,
        )
        if accepted.status == "REFUNDED":
            await mark_refunded(work)
        if not await complete_job(claimed.id, claimed.worker_id):
            raise RuntimeError(f"Worker lost the lease for job {claimed.id}")
        logger.info(
            "refund_accepted",
            extra={
                "event": "refund_accepted",
                "payment_attempt_id": str(work.payment_attempt_id),
                "gateway_payment_id": accepted.payment_id,
                "status": accepted.status,
            },
        )
    except PaymentGatewayError as error:
        if error.retryable:
            retry = await schedule_job_retry(claimed.id, claimed.worker_id, error.code)
            logger.warning(
                "refund_retry_scheduled" if retry.will_retry else "refund_retries_exhausted",
                extra={
                    "event": (
                        "refund_retry_scheduled" if retry.will_retry else "refund_retries_exhausted"
                    ),
                    "job_id": str(claimed.id),
                    "attempts": retry.attempts,
                    "delay_seconds": retry.delay_seconds,
                    "error_code": error.code,
                },
            )
        else:
            await fail_job(claimed.id, claimed.worker_id, error.code)
            logger.error(
                "refund_failed",
                extra={
                    "event": "refund_failed",
                    "job_id": str(claimed.id),
                    "error_code": error.code,
                },
            )


async def process_claimed_job(
    claimed: ClaimedJob,
    gateway: PaymentGatewayClient,
) -> None:
    if claimed.type == JobType.REFUND:
        await process_refund_job(claimed, gateway)
        return
    if claimed.type != JobType.CHARGE:
        await fail_job(claimed.id, claimed.worker_id, f"Unsupported job type: {claimed.type.value}")
        return

    work: ChargeWork | None = None
    try:
        work = await load_charge_work(claimed)
        if work.already_processed:
            await complete_job(claimed.id, claimed.worker_id)
            logger.info(
                "charge_callback_already_processed",
                extra={
                    "event": "charge_callback_already_processed",
                    "job_id": str(claimed.id),
                    "payment_attempt_id": str(work.payment_attempt_id),
                },
            )
            return
        logger.info(
            "charge_requested",
            extra={
                "event": "charge_requested",
                "payment_attempt_id": str(work.payment_attempt_id),
                "payment_ref": work.payment_ref,
                "attempt": claimed.attempts,
            },
        )
        accepted = await gateway.charge(
            amount_minor=work.amount_minor,
            currency=work.currency,
            booking_ref=work.booking_ref,
            payment_ref=work.payment_ref,
        )
        await persist_charge_accepted(claimed, work, accepted.payment_id)
        logger.info(
            "charge_accepted",
            extra={
                "event": "charge_accepted",
                "payment_attempt_id": str(work.payment_attempt_id),
                "gateway_payment_id": accepted.payment_id,
            },
        )
    except PaymentGatewayError as error:
        if error.retryable:
            retry = await schedule_job_retry(
                claimed.id,
                claimed.worker_id,
                error.code,
            )
            logger.warning(
                "charge_retry_scheduled" if retry.will_retry else "charge_retries_exhausted",
                extra={
                    "event": (
                        "charge_retry_scheduled" if retry.will_retry else "charge_retries_exhausted"
                    ),
                    "job_id": str(claimed.id),
                    "attempts": retry.attempts,
                    "delay_seconds": retry.delay_seconds,
                    "error_code": error.code,
                },
            )
        else:
            if work is not None:
                await mark_nonretryable_failure(work, error.code)
            await fail_job(claimed.id, claimed.worker_id, error.code)
            logger.error(
                "charge_failed",
                extra={
                    "event": "charge_failed",
                    "job_id": str(claimed.id),
                    "error_code": error.code,
                },
            )


async def process_next_job(gateway: PaymentGatewayClient, worker_id: str) -> bool:
    claimed = await claim_next_job(worker_id)
    if claimed is None:
        return False
    await process_claimed_job(claimed, gateway)
    return True
