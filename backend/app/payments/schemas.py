import uuid
from datetime import datetime

from pydantic import BaseModel

from app.common.enums import BookingStatus, JobStatus, PaymentStatus


class PaymentPendingResponse(BaseModel):
    booking_id: uuid.UUID
    booking_ref: str
    payment_attempt_id: uuid.UUID
    payment_ref: str
    status: BookingStatus
    amount_minor: int
    currency: str
    server_time: datetime


class PaymentDetailsResponse(BaseModel):
    booking_id: uuid.UUID
    payment_attempt_id: uuid.UUID
    payment_ref: str
    gateway_payment_id: str | None
    payment_status: PaymentStatus
    amount_minor: int
    currency: str
    job_status: JobStatus
    attempts: int
    next_attempt_at: datetime
    last_error: str | None
