import pytest

from app.bookings.models import Booking
from app.bookings.state_machine import InvalidBookingTransition, transition_booking
from app.common.enums import BookingStatus


def booking_in(status: BookingStatus) -> Booking:
    return Booking(status=status.value)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (BookingStatus.HELD, BookingStatus.OTP_VERIFIED),
        (BookingStatus.HELD, BookingStatus.EXPIRED),
        (BookingStatus.OTP_VERIFIED, BookingStatus.PAYMENT_PENDING),
        (BookingStatus.PAYMENT_PENDING, BookingStatus.CONFIRMED),
        (BookingStatus.PAYMENT_PENDING, BookingStatus.PAYMENT_FAILED),
        (BookingStatus.EXPIRED, BookingStatus.REFUND_PENDING),
        (BookingStatus.REFUND_PENDING, BookingStatus.REFUNDED),
    ],
)
def test_allowed_booking_transitions(current: BookingStatus, target: BookingStatus) -> None:
    booking = booking_in(current)
    assert transition_booking(booking, target)
    assert booking.status == target.value


def test_repeated_state_is_idempotent() -> None:
    booking = booking_in(BookingStatus.CONFIRMED)
    assert not transition_booking(booking, BookingStatus.CONFIRMED)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (BookingStatus.HELD, BookingStatus.CONFIRMED),
        (BookingStatus.EXPIRED, BookingStatus.CONFIRMED),
        (BookingStatus.CONFIRMED, BookingStatus.EXPIRED),
        (BookingStatus.REFUNDED, BookingStatus.HELD),
    ],
)
def test_invalid_booking_transitions_are_rejected(
    current: BookingStatus, target: BookingStatus
) -> None:
    booking = booking_in(current)
    with pytest.raises(InvalidBookingTransition):
        transition_booking(booking, target)
    assert booking.status == current.value
