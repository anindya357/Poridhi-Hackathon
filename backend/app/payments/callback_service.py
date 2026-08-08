import logging
import uuid
from dataclasses import dataclass

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.bookings.expiration import database_now
from app.bookings.models import Booking
from app.bookings.state_machine import InvalidBookingTransition, transition_booking
from app.common.cache import invalidate_seat_maps
from app.common.enums import BookingStatus, JobType, PaymentStatus, SeatStatus
from app.common.errors import ApiError
from app.jobs.service import enqueue_job
from app.payments.callback_schemas import PaymentCallbackPayload, PaymentCallbackResponse
from app.payments.models import PaymentAttempt, PaymentEvent
from app.showtimes.models import ShowSeat

logger = logging.getLogger("cinemaseat.payment_callbacks")


@dataclass(frozen=True)
class CallbackOutcome:
    action: str
    booking_id: uuid.UUID | None = None
    payment_attempt_id: uuid.UUID | None = None


async def insert_event_once(
    session: AsyncSession,
    payload: PaymentCallbackPayload,
) -> uuid.UUID | None:
    event_row_id = uuid.uuid4()
    inserted_id = await session.scalar(
        insert(PaymentEvent)
        .values(
            id=event_row_id,
            event_id=payload.event_id,
            gateway_payment_id=payload.payment_id,
            booking_ref=payload.booking_ref,
            status=payload.status,
            amount_minor=payload.amount,
            payload=payload.model_dump(mode="json"),
        )
        .on_conflict_do_nothing(index_elements=["event_id"])
        .returning(PaymentEvent.id)
    )
    return inserted_id


def transition_if_allowed(booking: Booking, target: BookingStatus) -> bool:
    try:
        return transition_booking(booking, target)
    except InvalidBookingTransition:
        return False


async def process_payment_callback(
    session: AsyncSession,
    payload: PaymentCallbackPayload,
) -> PaymentCallbackResponse:
    outcome = CallbackOutcome(action="ignored")
    confirmed_showtime_id: uuid.UUID | None = None
    async with session.begin():
        event_row_id = await insert_event_once(session, payload)
        if event_row_id is None:
            logger.info(
                "duplicate_callback_ignored",
                extra={
                    "event": "duplicate_callback_ignored",
                    "event_id": payload.event_id,
                    "booking_ref": payload.booking_ref,
                },
            )
            return PaymentCallbackResponse(received=True, duplicate=True, action="duplicate")

        booking = await session.scalar(
            select(Booking).where(Booking.booking_ref == payload.booking_ref).with_for_update()
        )
        if booking is None:
            raise ApiError(404, "BOOKING_NOT_FOUND", "The callback booking does not exist.")

        attempt = await session.scalar(
            select(PaymentAttempt).where(PaymentAttempt.booking_id == booking.id).with_for_update()
        )
        if attempt is None:
            raise ApiError(404, "PAYMENT_NOT_FOUND", "The callback payment does not exist.")
        if attempt.amount_minor != payload.amount or attempt.currency != payload.currency:
            raise ApiError(
                400,
                "PAYMENT_AMOUNT_MISMATCH",
                "The callback amount or currency does not match the payment attempt.",
            )
        if attempt.gateway_payment_id not in (None, payload.payment_id):
            raise ApiError(
                409,
                "PAYMENT_ID_MISMATCH",
                "The callback payment ID conflicts with the recorded gateway payment.",
            )
        attempt.gateway_payment_id = payload.payment_id

        show_seat = await session.scalar(
            select(ShowSeat)
            .where(
                ShowSeat.showtime_id == booking.showtime_id,
                ShowSeat.seat_id == booking.seat_id,
            )
            .with_for_update()
        )
        now = await database_now(session)

        if payload.status == "FAILED":
            if attempt.status not in {
                PaymentStatus.SUCCEEDED.value,
                PaymentStatus.REFUND_PENDING.value,
                PaymentStatus.REFUNDED.value,
            }:
                attempt.status = PaymentStatus.FAILED.value
                transition_if_allowed(booking, BookingStatus.PAYMENT_FAILED)
                outcome = CallbackOutcome("payment_failed", booking.id, attempt.id)
            else:
                outcome = CallbackOutcome("failure_ignored_after_success", booking.id, attempt.id)

        elif payload.status == "SUCCEEDED":
            already_settled = attempt.status in {
                PaymentStatus.SUCCEEDED.value,
                PaymentStatus.REFUND_PENDING.value,
                PaymentStatus.REFUNDED.value,
            }
            if already_settled:
                outcome = CallbackOutcome("success_already_processed", booking.id, attempt.id)
            else:
                owns_valid_hold = (
                    show_seat is not None
                    and show_seat.status == SeatStatus.HELD.value
                    and show_seat.booking_id == booking.id
                    and show_seat.held_until is not None
                    and show_seat.held_until > now
                    and booking.status == BookingStatus.PAYMENT_PENDING.value
                )
                attempt.status = PaymentStatus.SUCCEEDED.value
                if owns_valid_hold:
                    assert show_seat is not None
                    show_seat.status = SeatStatus.BOOKED.value
                    show_seat.held_until = None
                    show_seat.updated_at = func.now()
                    transition_booking(booking, BookingStatus.CONFIRMED)
                    confirmed_showtime_id = booking.showtime_id
                    outcome = CallbackOutcome("booking_confirmed", booking.id, attempt.id)
                else:
                    attempt.status = PaymentStatus.REFUND_PENDING.value
                    transitioned = transition_if_allowed(booking, BookingStatus.REFUND_PENDING)
                    if not transitioned and booking.status != BookingStatus.REFUND_PENDING.value:
                        raise ApiError(
                            409,
                            "INVALID_BOOKING_STATE",
                            "The late payment cannot enter refund processing.",
                        )
                    enqueue_job(
                        session,
                        JobType.REFUND,
                        {"payment_attempt_id": str(attempt.id)},
                    )
                    outcome = CallbackOutcome("refund_enqueued", booking.id, attempt.id)

        else:  # REFUNDED
            if attempt.status != PaymentStatus.REFUNDED.value:
                attempt.status = PaymentStatus.REFUNDED.value
                if booking.status == BookingStatus.EXPIRED.value:
                    transition_booking(booking, BookingStatus.REFUND_PENDING)
                transition_if_allowed(booking, BookingStatus.REFUNDED)
                outcome = CallbackOutcome("refund_completed", booking.id, attempt.id)
            else:
                outcome = CallbackOutcome("refund_already_processed", booking.id, attempt.id)

        await session.execute(
            update(PaymentEvent)
            .where(PaymentEvent.id == event_row_id)
            .values(processed_at=func.now())
        )

    if confirmed_showtime_id is not None:
        await invalidate_seat_maps((confirmed_showtime_id,))
    log_level = logging.INFO
    logger.log(
        log_level,
        outcome.action,
        extra={
            "event": outcome.action,
            "event_id": payload.event_id,
            "booking_ref": payload.booking_ref,
            "booking_id": str(outcome.booking_id) if outcome.booking_id else None,
            "payment_attempt_id": (
                str(outcome.payment_attempt_id) if outcome.payment_attempt_id else None
            ),
        },
    )
    return PaymentCallbackResponse(received=True, duplicate=False, action=outcome.action)
