"""Import all ORM models so Alembic sees one complete metadata graph."""

from app.bookings.models import Booking
from app.catalog.models import Movie, Screen, Seat, Theatre
from app.jobs.models import Job
from app.otp.models import OtpChallenge
from app.payments.models import PaymentAttempt, PaymentEvent
from app.showtimes.models import ShowSeat, Showtime

__all__ = [
    "Booking",
    "Job",
    "Movie",
    "OtpChallenge",
    "PaymentAttempt",
    "PaymentEvent",
    "Screen",
    "Seat",
    "ShowSeat",
    "Showtime",
    "Theatre",
]
