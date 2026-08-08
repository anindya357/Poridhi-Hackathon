from dataclasses import dataclass

from app.bookings.models import Booking
from app.common.enums import BookingStatus


@dataclass(frozen=True)
class InvalidBookingTransition(ValueError):
    current: BookingStatus
    target: BookingStatus

    def __str__(self) -> str:
        return f"Booking cannot transition from {self.current.value} to {self.target.value}."


ALLOWED_BOOKING_TRANSITIONS: dict[BookingStatus, frozenset[BookingStatus]] = {
    BookingStatus.HELD: frozenset(
        {
            BookingStatus.OTP_VERIFIED,
            BookingStatus.EXPIRED,
        }
    ),
    BookingStatus.OTP_VERIFIED: frozenset(
        {
            BookingStatus.PAYMENT_PENDING,
            BookingStatus.EXPIRED,
        }
    ),
    BookingStatus.PAYMENT_PENDING: frozenset(
        {
            BookingStatus.CONFIRMED,
            BookingStatus.PAYMENT_FAILED,
            BookingStatus.EXPIRED,
            BookingStatus.REFUND_PENDING,
        }
    ),
    BookingStatus.PAYMENT_FAILED: frozenset({BookingStatus.EXPIRED, BookingStatus.REFUND_PENDING}),
    BookingStatus.EXPIRED: frozenset({BookingStatus.REFUND_PENDING}),
    BookingStatus.REFUND_PENDING: frozenset({BookingStatus.REFUNDED}),
    BookingStatus.CONFIRMED: frozenset(),
    BookingStatus.REFUNDED: frozenset(),
}

EXPIRABLE_BOOKING_STATUSES = frozenset(
    {
        BookingStatus.HELD,
        BookingStatus.OTP_VERIFIED,
        BookingStatus.PAYMENT_PENDING,
        BookingStatus.PAYMENT_FAILED,
    }
)


def transition_booking(booking: Booking, target: BookingStatus) -> bool:
    """Apply one validated transition; repeated delivery of the same state is a no-op."""
    current = BookingStatus(booking.status)
    if current == target:
        return False
    if target not in ALLOWED_BOOKING_TRANSITIONS[current]:
        raise InvalidBookingTransition(current=current, target=target)
    booking.status = target.value
    return True
