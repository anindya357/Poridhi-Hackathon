from enum import Enum


class StringEnum(str, Enum):
    """JSON- and database-friendly string enum."""


class SeatStatus(StringEnum):
    AVAILABLE = "AVAILABLE"
    HELD = "HELD"
    BOOKED = "BOOKED"


class BookingStatus(StringEnum):
    HELD = "HELD"
    OTP_VERIFIED = "OTP_VERIFIED"
    PAYMENT_PENDING = "PAYMENT_PENDING"
    CONFIRMED = "CONFIRMED"
    PAYMENT_FAILED = "PAYMENT_FAILED"
    EXPIRED = "EXPIRED"
    REFUND_PENDING = "REFUND_PENDING"
    REFUNDED = "REFUNDED"


class JobStatus(StringEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    DONE = "DONE"
    FAILED = "FAILED"


class PaymentStatus(StringEnum):
    CREATED = "CREATED"
    PENDING = "PENDING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    REFUND_PENDING = "REFUND_PENDING"
    REFUNDED = "REFUNDED"


class JobType(StringEnum):
    CHARGE = "CHARGE"
    REFUND = "REFUND"
    EXPIRE_HOLDS = "EXPIRE_HOLDS"
