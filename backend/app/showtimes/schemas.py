import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.common.enums import SeatStatus


class SeatMapItem(BaseModel):
    seat_id: uuid.UUID
    label: str
    row_label: str
    seat_number: int
    price_minor: int
    currency: str
    status: SeatStatus
    held_until: datetime | None


class SeatMapResponse(BaseModel):
    showtime_id: uuid.UUID
    server_time: datetime
    seats: list[SeatMapItem]


class HoldRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seat_id: uuid.UUID


class HoldResponse(BaseModel):
    booking_id: uuid.UUID
    booking_ref: str
    showtime_id: uuid.UUID
    seat_id: uuid.UUID
    status: str
    amount_minor: int
    currency: str
    server_time: datetime
    expires_at: datetime
