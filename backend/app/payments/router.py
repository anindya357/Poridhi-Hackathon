import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.payments.schemas import PaymentDetailsResponse, PaymentPendingResponse
from app.payments.service import get_payment_details, initiate_payment

router = APIRouter(prefix="/api/v1/bookings", tags=["payments"])
SessionDependency = Annotated[AsyncSession, Depends(get_session)]


@router.post(
    "/{booking_id}/pay",
    response_model=PaymentPendingResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def pay_for_booking(
    booking_id: uuid.UUID,
    session: SessionDependency,
) -> PaymentPendingResponse:
    return await initiate_payment(session, booking_id)


@router.get("/{booking_id}/payment", response_model=PaymentDetailsResponse)
async def get_booking_payment(
    booking_id: uuid.UUID,
    session: SessionDependency,
) -> PaymentDetailsResponse:
    return await get_payment_details(session, booking_id)
