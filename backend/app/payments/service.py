import logging
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bookings.expiration import require_hold_for_payment
from app.bookings.models import Booking
from app.bookings.state_machine import transition_booking
from app.common.enums import BookingStatus, JobStatus, JobType, PaymentStatus
from app.common.errors import ApiError
from app.jobs.models import Job
from app.jobs.service import enqueue_job
from app.payments.models import PaymentAttempt
from app.payments.schemas import PaymentDetailsResponse, PaymentPendingResponse

logger = logging.getLogger("cinemaseat.payments")


async def initiate_payment(
    session: AsyncSession,
    booking_id: uuid.UUID,
) -> PaymentPendingResponse:
    payment_attempt_id = uuid.uuid4()
    payment_ref = f"pmt_{payment_attempt_id.hex}"

    async with session.begin():
        booking = await session.scalar(
            select(Booking).where(Booking.id == booking_id).with_for_update()
        )
        if booking is None:
            raise ApiError(404, "BOOKING_NOT_FOUND", "The requested booking does not exist.")

        existing_attempt = await session.scalar(
            select(PaymentAttempt.id).where(PaymentAttempt.booking_id == booking_id)
        )
        if existing_attempt is not None or booking.status == BookingStatus.PAYMENT_PENDING.value:
            raise ApiError(
                409,
                "PAYMENT_ALREADY_INITIATED",
                "Payment has already been initiated for this booking.",
            )

        active_hold = await require_hold_for_payment(session, booking)
        payment_attempt = PaymentAttempt(
            id=payment_attempt_id,
            booking_id=booking_id,
            payment_ref=payment_ref,
            amount_minor=active_hold.price_minor,
            currency=active_hold.currency,
            status=PaymentStatus.CREATED.value,
        )
        session.add(payment_attempt)
        transition_booking(booking, BookingStatus.PAYMENT_PENDING)
        enqueue_job(
            session,
            JobType.CHARGE,
            {"payment_attempt_id": str(payment_attempt_id)},
        )

    logger.info(
        "payment_job_created",
        extra={
            "event": "payment_job_created",
            "booking_id": str(booking_id),
            "payment_attempt_id": str(payment_attempt_id),
            "payment_ref": payment_ref,
        },
    )
    return PaymentPendingResponse(
        booking_id=booking_id,
        booking_ref=booking.booking_ref,
        payment_attempt_id=payment_attempt_id,
        payment_ref=payment_ref,
        status=BookingStatus.PAYMENT_PENDING,
        amount_minor=active_hold.price_minor,
        currency=active_hold.currency,
        server_time=active_hold.server_time,
    )


async def get_payment_details(
    session: AsyncSession,
    booking_id: uuid.UUID,
) -> PaymentDetailsResponse:
    attempt = await session.scalar(
        select(PaymentAttempt).where(PaymentAttempt.booking_id == booking_id)
    )
    if attempt is None:
        booking_exists = await session.scalar(select(Booking.id).where(Booking.id == booking_id))
        if booking_exists is None:
            raise ApiError(404, "BOOKING_NOT_FOUND", "The requested booking does not exist.")
        raise ApiError(404, "PAYMENT_NOT_FOUND", "No payment exists for this booking.")

    job = await session.scalar(
        select(Job)
        .where(Job.payload["payment_attempt_id"].as_string() == str(attempt.id))
        .order_by(Job.created_at.desc())
        .limit(1)
    )
    if job is None:
        raise ApiError(500, "PAYMENT_JOB_MISSING", "The payment job could not be found.")
    return PaymentDetailsResponse(
        booking_id=booking_id,
        payment_attempt_id=attempt.id,
        payment_ref=attempt.payment_ref,
        gateway_payment_id=attempt.gateway_payment_id,
        payment_status=PaymentStatus(attempt.status),
        amount_minor=attempt.amount_minor,
        currency=attempt.currency,
        job_status=JobStatus(job.status),
        attempts=job.attempts,
        next_attempt_at=job.next_attempt_at,
        last_error=job.last_error,
    )
