from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PaymentCallbackPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(min_length=1, max_length=120)
    payment_id: str = Field(min_length=1, max_length=100)
    booking_ref: str = Field(min_length=1, max_length=64)
    status: Literal["SUCCEEDED", "FAILED", "REFUNDED"]
    amount: int = Field(gt=0)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    timestamp: datetime


class PaymentCallbackResponse(BaseModel):
    received: Literal[True]
    duplicate: bool
    action: str
