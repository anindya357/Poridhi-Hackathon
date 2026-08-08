import uuid
from datetime import datetime

from pydantic import BaseModel

from app.common.enums import BookingStatus


class BookingResponse(BaseModel):
    booking_id: uuid.UUID
    booking_ref: str
    showtime_id: uuid.UUID
    seat_id: uuid.UUID
    seat_label: str
    status: BookingStatus
    phone: str | None
    amount_minor: int
    currency: str
    hold_expires_at: datetime
    otp_verified_at: datetime | None
    server_time: datetime
