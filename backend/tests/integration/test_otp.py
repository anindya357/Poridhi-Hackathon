import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, update

from app.bookings.expiration import require_hold_for_payment
from app.bookings.models import Booking
from app.common.enums import BookingStatus
from app.common.errors import ApiError
from app.db import SessionFactory
from app.main import app
from app.otp.gateway import OtpGatewayError, get_otp_gateway_client
from app.otp.models import OtpChallenge
from app.showtimes.models import ShowSeat
from tests.integration.test_catalog_and_holds import reset_seat, seat_id_for
from tests.integration.test_expiration import create_hold, expire_rows

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def send_otp(client: AsyncClient, booking_id: str, phone: str = "01712345678"):
    return await client.post(
        f"/api/v1/bookings/{booking_id}/otp/send",
        json={"phone": phone},
    )


async def test_successful_send_and_verify_unlocks_payment() -> None:
    seat_id = await seat_id_for("D1")
    await reset_seat(seat_id)
    transport = ASGITransport(app=app)
    try:
        held = await create_hold(seat_id)
        booking_id = uuid.UUID(held["booking_id"])

        async with SessionFactory.begin() as session:
            booking = await session.get(Booking, booking_id)
            assert booking is not None
            with pytest.raises(ApiError) as before_verification:
                await require_hold_for_payment(session, booking)
        assert before_verification.value.code == "INVALID_BOOKING_STATE"

        async with AsyncClient(transport=transport, base_url="http://test") as client:
            sent = await send_otp(client, str(booking_id), "+880 1712-345678")
            assert sent.status_code == 202
            assert sent.json()["status"] == "SENT"
            assert sent.json()["ref"].startswith("otp_")

            verified = await client.post(
                f"/api/v1/bookings/{booking_id}/otp/verify",
                json={"code": "123456"},
            )
            assert verified.status_code == 200
            assert verified.json()["verified"] is True
            assert verified.json()["status"] == BookingStatus.OTP_VERIFIED.value

            booking_response = await client.get(f"/api/v1/bookings/{booking_id}")
            assert booking_response.json()["status"] == BookingStatus.OTP_VERIFIED.value
            assert booking_response.json()["phone"] == "01712345678"

        async with SessionFactory.begin() as session:
            booking = await session.get(Booking, booking_id)
            assert booking is not None
            active_hold = await require_hold_for_payment(session, booking)
            assert active_hold.held_until is not None

        async with SessionFactory() as session:
            challenge = await session.scalar(
                select(OtpChallenge).where(OtpChallenge.booking_id == booking_id)
            )
        assert challenge is not None
        assert challenge.send_status == "SENT"
        assert challenge.verified is True
        assert challenge.verified_at is not None
    finally:
        await reset_seat(seat_id)


async def test_invalid_otp_does_not_change_booking_state() -> None:
    seat_id = await seat_id_for("D2")
    await reset_seat(seat_id)
    transport = ASGITransport(app=app)
    try:
        held = await create_hold(seat_id)
        booking_id = uuid.UUID(held["booking_id"])
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            assert (await send_otp(client, str(booking_id))).status_code == 202
            invalid = await client.post(
                f"/api/v1/bookings/{booking_id}/otp/verify",
                json={"code": "000000"},
            )
        assert invalid.status_code == 400
        assert invalid.json()["error"]["code"] == "OTP_INVALID"

        async with SessionFactory() as session:
            booking_status = await session.scalar(
                select(Booking.status).where(Booking.id == booking_id)
            )
            verified = await session.scalar(
                select(OtpChallenge.verified).where(OtpChallenge.booking_id == booking_id)
            )
        assert booking_status == BookingStatus.HELD.value
        assert verified is False
    finally:
        await reset_seat(seat_id)


async def test_expired_booking_cannot_send_or_verify_otp() -> None:
    send_seat_id = await seat_id_for("D3")
    verify_seat_id = await seat_id_for("D4")
    await reset_seat(send_seat_id)
    await reset_seat(verify_seat_id)
    transport = ASGITransport(app=app)
    try:
        expired_before_send = await create_hold(send_seat_id)
        send_booking_id = uuid.UUID(expired_before_send["booking_id"])
        await expire_rows(send_seat_id, send_booking_id)

        expired_before_verify = await create_hold(verify_seat_id)
        verify_booking_id = uuid.UUID(expired_before_verify["booking_id"])
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            blocked_send = await send_otp(client, str(send_booking_id))
            assert (await send_otp(client, str(verify_booking_id))).status_code == 202
            await expire_rows(verify_seat_id, verify_booking_id)
            blocked_verify = await client.post(
                f"/api/v1/bookings/{verify_booking_id}/otp/verify",
                json={"code": "123456"},
            )

        assert blocked_send.status_code == 409
        assert blocked_send.json()["error"]["code"] == "BOOKING_EXPIRED"
        assert blocked_verify.status_code == 409
        assert blocked_verify.json()["error"]["code"] == "BOOKING_EXPIRED"
    finally:
        await reset_seat(send_seat_id)
        await reset_seat(verify_seat_id)


async def test_terminal_booking_cannot_verify_otp() -> None:
    seat_id = await seat_id_for("D5")
    await reset_seat(seat_id)
    transport = ASGITransport(app=app)
    try:
        held = await create_hold(seat_id)
        booking_id = uuid.UUID(held["booking_id"])
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            assert (await send_otp(client, str(booking_id))).status_code == 202

            async with SessionFactory.begin() as session:
                await session.execute(
                    update(ShowSeat)
                    .where(ShowSeat.booking_id == booking_id)
                    .values(status="BOOKED")
                )
                await session.execute(
                    update(Booking)
                    .where(Booking.id == booking_id)
                    .values(status=BookingStatus.CONFIRMED.value)
                )

            response = await client.post(
                f"/api/v1/bookings/{booking_id}/otp/verify",
                json={"code": "123456"},
            )
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "INVALID_BOOKING_STATE"
    finally:
        await reset_seat(seat_id)


class TimeoutOtpGateway:
    async def send_otp(self, phone: str, ref: str) -> None:
        raise OtpGatewayError("timeout", "OTP_GATEWAY_TIMEOUT")

    async def verify_otp(self, ref: str, code: str) -> None:
        raise AssertionError("verify_otp should not be called in this test")


async def test_gateway_timeout_is_controlled_and_does_not_corrupt_state() -> None:
    seat_id = await seat_id_for("D6")
    await reset_seat(seat_id)
    transport = ASGITransport(app=app)
    app.dependency_overrides[get_otp_gateway_client] = lambda: TimeoutOtpGateway()
    try:
        held = await create_hold(seat_id)
        booking_id = uuid.UUID(held["booking_id"])
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await send_otp(client, str(booking_id))
        assert response.status_code == 504
        assert response.json()["error"]["code"] == "OTP_GATEWAY_TIMEOUT"

        async with SessionFactory() as session:
            booking = await session.get(Booking, booking_id)
            challenge = await session.scalar(
                select(OtpChallenge).where(OtpChallenge.booking_id == booking_id)
            )
        assert booking is not None
        assert booking.status == BookingStatus.HELD.value
        assert booking.phone is None
        assert challenge is not None
        assert challenge.send_status == "FAILED"
        assert challenge.last_error == "OTP_GATEWAY_TIMEOUT"
        assert challenge.verified is False
    finally:
        app.dependency_overrides.pop(get_otp_gateway_client, None)
        await reset_seat(seat_id)


async def test_repeat_send_is_rate_limited() -> None:
    seat_id = await seat_id_for("D7")
    await reset_seat(seat_id)
    transport = ASGITransport(app=app)
    try:
        held = await create_hold(seat_id)
        booking_id = uuid.UUID(held["booking_id"])
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            first = await send_otp(client, str(booking_id))
            second = await send_otp(client, str(booking_id))
        assert first.status_code == 202
        assert second.status_code == 429
        assert second.json()["error"]["code"] == "OTP_RESEND_TOO_SOON"
        assert second.json()["error"]["details"]["retry_after_seconds"] >= 1

        async with SessionFactory() as session:
            challenge_count = await session.scalar(
                select(func.count())
                .select_from(OtpChallenge)
                .where(OtpChallenge.booking_id == booking_id)
            )
        assert challenge_count == 1
    finally:
        await reset_seat(seat_id)


async def test_invalid_phone_is_rejected_before_gateway_call() -> None:
    seat_id = await seat_id_for("D8")
    await reset_seat(seat_id)
    transport = ASGITransport(app=app)
    try:
        held = await create_hold(seat_id)
        booking_id = uuid.UUID(held["booking_id"])
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await send_otp(client, str(booking_id), "not-a-phone")
        assert response.status_code == 422

        async with SessionFactory() as session:
            challenge_count = await session.scalar(
                select(func.count())
                .select_from(OtpChallenge)
                .where(OtpChallenge.booking_id == booking_id)
            )
        assert challenge_count == 0
    finally:
        await reset_seat(seat_id)


async def test_gateway_enforces_five_otp_attempt_limit() -> None:
    seat_id = await seat_id_for("D9")
    await reset_seat(seat_id)
    transport = ASGITransport(app=app)
    try:
        held = await create_hold(seat_id)
        booking_id = uuid.UUID(held["booking_id"])
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            assert (await send_otp(client, str(booking_id))).status_code == 202
            responses = [
                await client.post(
                    f"/api/v1/bookings/{booking_id}/otp/verify",
                    json={"code": "000000"},
                )
                for _ in range(6)
            ]
        assert all(response.status_code == 400 for response in responses[:5])
        assert responses[5].status_code == 429
        assert responses[5].json()["error"]["code"] == "OTP_TOO_MANY_ATTEMPTS"

        async with SessionFactory() as session:
            booking = await session.get(Booking, booking_id)
            challenge = await session.scalar(
                select(OtpChallenge).where(OtpChallenge.booking_id == booking_id)
            )
        assert booking is not None and booking.status == BookingStatus.HELD.value
        assert challenge is not None and challenge.verified is False
    finally:
        await reset_seat(seat_id)
