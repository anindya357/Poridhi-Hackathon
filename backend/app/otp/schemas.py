import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.common.enums import BookingStatus

BANGLADESH_PHONE_PATTERN = re.compile(r"^01[3-9]\d{8}$")


def normalize_phone(value: str) -> str:
    compact = re.sub(r"[\s()-]", "", value)
    if compact.startswith("+880"):
        compact = "0" + compact[4:]
    elif compact.startswith("880"):
        compact = "0" + compact[3:]
    if not BANGLADESH_PHONE_PATTERN.fullmatch(compact):
        raise ValueError("Phone must be a valid Bangladeshi mobile number.")
    return compact


class OtpSendRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    phone: str

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value: str) -> str:
        return normalize_phone(value)


class OtpSendResponse(BaseModel):
    ref: str
    status: Literal["SENT"]
    retry_after_seconds: int


class OtpVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(pattern=r"^\d{6}$")


class OtpVerifyResponse(BaseModel):
    verified: Literal[True]
    status: Literal[BookingStatus.OTP_VERIFIED]
    verified_at: datetime
