import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.otp.gateway import OtpGatewayClient, get_otp_gateway_client
from app.otp.schemas import (
    OtpSendRequest,
    OtpSendResponse,
    OtpVerifyRequest,
    OtpVerifyResponse,
)
from app.otp.service import send_otp, verify_otp

router = APIRouter(prefix="/api/v1/bookings", tags=["otp"])
SessionDependency = Annotated[AsyncSession, Depends(get_session)]
GatewayDependency = Annotated[OtpGatewayClient, Depends(get_otp_gateway_client)]


@router.post(
    "/{booking_id}/otp/send",
    response_model=OtpSendResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def send_booking_otp(
    booking_id: uuid.UUID,
    payload: OtpSendRequest,
    session: SessionDependency,
    gateway: GatewayDependency,
) -> OtpSendResponse:
    return await send_otp(session, gateway, booking_id, payload.phone)


@router.post("/{booking_id}/otp/verify", response_model=OtpVerifyResponse)
async def verify_booking_otp(
    booking_id: uuid.UUID,
    payload: OtpVerifyRequest,
    session: SessionDependency,
    gateway: GatewayDependency,
) -> OtpVerifyResponse:
    return await verify_otp(session, gateway, booking_id, payload.code)
