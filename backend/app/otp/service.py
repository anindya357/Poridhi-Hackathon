import logging
import math
import uuid
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bookings.expiration import require_hold_for_otp
from app.bookings.models import Booking
from app.bookings.state_machine import transition_booking
from app.common.enums import BookingStatus
from app.common.errors import ApiError
from app.config import get_settings
from app.otp.gateway import OtpGatewayClient, OtpGatewayError
from app.otp.models import OtpChallenge
from app.otp.schemas import OtpSendResponse, OtpVerifyResponse

logger = logging.getLogger("cinemaseat.otp")
SEND_ACTIVE_STATUSES = ("PENDING", "SENT")


async def get_booking_for_update(session: AsyncSession, booking_id: uuid.UUID) -> Booking:
    booking = await session.scalar(
        select(Booking).where(Booking.id == booking_id).with_for_update()
    )
    if booking is None:
        raise ApiError(404, "BOOKING_NOT_FOUND", "The requested booking does not exist.")
    return booking


async def mark_challenge_failed(
    session: AsyncSession,
    challenge_id: uuid.UUID,
    error: OtpGatewayError,
) -> None:
    async with session.begin():
        challenge = await session.get(OtpChallenge, challenge_id)
        if challenge is not None:
            challenge.send_status = "FAILED"
            challenge.last_error = error.code


def gateway_api_error(error: OtpGatewayError) -> ApiError:
    if error.kind == "timeout":
        return ApiError(504, "OTP_GATEWAY_TIMEOUT", "The OTP gateway timed out. Please retry.")
    if error.kind == "unavailable" or (error.status_code and error.status_code >= 500):
        return ApiError(
            503,
            "OTP_GATEWAY_UNAVAILABLE",
            "The OTP gateway is temporarily unavailable. Please retry.",
        )
    if error.code == "OTP_INVALID":
        return ApiError(400, "OTP_INVALID", "The OTP code is invalid.")
    if error.code == "OTP_EXPIRED":
        return ApiError(400, "OTP_EXPIRED", "The OTP code has expired. Request a new code.")
    if error.code == "TOO_MANY_ATTEMPTS":
        return ApiError(429, "OTP_TOO_MANY_ATTEMPTS", "Too many OTP verification attempts.")
    if error.code == "OTP_NOT_FOUND":
        return ApiError(400, "OTP_CHALLENGE_NOT_FOUND", "Request a new OTP code.")
    return ApiError(502, "OTP_GATEWAY_ERROR", "The OTP gateway returned an invalid response.")


async def send_otp(
    session: AsyncSession,
    gateway: OtpGatewayClient,
    booking_id: uuid.UUID,
    phone: str,
) -> OtpSendResponse:
    settings = get_settings()
    challenge_id = uuid.uuid4()
    gateway_ref = f"otp_{uuid.uuid4().hex}"

    async with session.begin():
        booking = await get_booking_for_update(session, booking_id)
        active_hold = await require_hold_for_otp(session, booking)
        latest = await session.scalar(
            select(OtpChallenge)
            .where(
                OtpChallenge.booking_id == booking_id,
                OtpChallenge.send_status.in_(SEND_ACTIVE_STATUSES),
            )
            .order_by(OtpChallenge.created_at.desc())
            .limit(1)
        )
        if latest is not None and settings.otp_resend_cooldown_seconds > 0:
            resend_at = latest.created_at + timedelta(seconds=settings.otp_resend_cooldown_seconds)
            if resend_at > active_hold.server_time:
                retry_after = max(
                    1,
                    math.ceil((resend_at - active_hold.server_time).total_seconds()),
                )
                raise ApiError(
                    429,
                    "OTP_RESEND_TOO_SOON",
                    "An OTP was sent recently. Wait before requesting another.",
                    {"retry_after_seconds": retry_after},
                )

        session.add(
            OtpChallenge(
                id=challenge_id,
                booking_id=booking_id,
                phone=phone,
                ref=gateway_ref,
                send_status="PENDING",
            )
        )

    logger.info(
        "otp_send_requested",
        extra={
            "event": "otp_send_requested",
            "booking_id": str(booking_id),
            "otp_ref": gateway_ref,
        },
    )
    try:
        await gateway.send_otp(phone, gateway_ref)
    except OtpGatewayError as error:
        await mark_challenge_failed(session, challenge_id, error)
        logger.warning(
            "otp_send_failed",
            extra={
                "event": "otp_send_failed",
                "booking_id": str(booking_id),
                "otp_ref": gateway_ref,
                "error_code": error.code,
            },
        )
        raise gateway_api_error(error) from error

    async with session.begin():
        challenge = await session.get(OtpChallenge, challenge_id)
        reloaded_booking = await session.get(Booking, booking_id)
        assert challenge is not None and reloaded_booking is not None
        challenge.send_status = "SENT"
        challenge.last_error = None
        reloaded_booking.phone = phone

    return OtpSendResponse(
        ref=gateway_ref,
        status="SENT",
        retry_after_seconds=settings.otp_resend_cooldown_seconds,
    )


async def verify_otp(
    session: AsyncSession,
    gateway: OtpGatewayClient,
    booking_id: uuid.UUID,
    code: str,
) -> OtpVerifyResponse:
    async with session.begin():
        booking = await get_booking_for_update(session, booking_id)
        await require_hold_for_otp(session, booking)
        challenge = await session.scalar(
            select(OtpChallenge)
            .where(
                OtpChallenge.booking_id == booking_id,
                OtpChallenge.send_status == "SENT",
                OtpChallenge.verified.is_(False),
            )
            .order_by(OtpChallenge.created_at.desc())
            .limit(1)
        )
        if challenge is None:
            raise ApiError(
                400,
                "OTP_CHALLENGE_NOT_FOUND",
                "Send an OTP before attempting verification.",
            )
        challenge_id = challenge.id
        gateway_ref = challenge.ref

    try:
        await gateway.verify_otp(gateway_ref, code)
    except OtpGatewayError as error:
        raise gateway_api_error(error) from error

    async with session.begin():
        booking = await get_booking_for_update(session, booking_id)
        active_hold = await require_hold_for_otp(session, booking)
        challenge = await session.scalar(
            select(OtpChallenge)
            .where(
                OtpChallenge.id == challenge_id,
                OtpChallenge.send_status == "SENT",
                OtpChallenge.verified.is_(False),
            )
            .with_for_update()
        )
        if challenge is None:
            raise ApiError(409, "OTP_ALREADY_USED", "The OTP challenge is no longer active.")

        challenge.verified = True
        challenge.verified_at = active_hold.server_time
        booking.otp_verified_at = active_hold.server_time
        booking.phone = challenge.phone
        transition_booking(booking, BookingStatus.OTP_VERIFIED)

    logger.info(
        "otp_verified",
        extra={
            "event": "otp_verified",
            "booking_id": str(booking_id),
            "otp_ref": gateway_ref,
        },
    )
    return OtpVerifyResponse(
        verified=True,
        status=BookingStatus.OTP_VERIFIED,
        verified_at=active_hold.server_time,
    )
