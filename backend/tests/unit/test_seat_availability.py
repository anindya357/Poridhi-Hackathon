from datetime import datetime, timedelta, timezone

from app.common.enums import SeatStatus
from app.showtimes.service import logical_seat_state


def test_active_hold_remains_held() -> None:
    now = datetime.now(timezone.utc)
    status, held_until = logical_seat_state(
        SeatStatus.HELD,
        now + timedelta(microseconds=1),
        now,
    )
    assert status == SeatStatus.HELD
    assert held_until == now + timedelta(microseconds=1)


def test_hold_is_available_at_exact_expiration_boundary() -> None:
    now = datetime.now(timezone.utc)
    status, held_until = logical_seat_state(SeatStatus.HELD, now, now)
    assert status == SeatStatus.AVAILABLE
    assert held_until is None


def test_expired_hold_is_logically_available() -> None:
    now = datetime.now(timezone.utc)
    status, held_until = logical_seat_state(
        SeatStatus.HELD,
        now - timedelta(seconds=1),
        now,
    )
    assert status == SeatStatus.AVAILABLE
    assert held_until is None


def test_booked_seat_never_becomes_logically_available() -> None:
    now = datetime.now(timezone.utc)
    status, held_until = logical_seat_state(
        SeatStatus.BOOKED,
        now - timedelta(days=1),
        now,
    )
    assert status == SeatStatus.BOOKED
    assert held_until == now - timedelta(days=1)
