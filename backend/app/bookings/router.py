import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.bookings.schemas import BookingResponse
from app.bookings.service import get_booking
from app.db import get_session

router = APIRouter(prefix="/api/v1/bookings", tags=["bookings"])
SessionDependency = Annotated[AsyncSession, Depends(get_session)]


@router.get("/{booking_id}", response_model=BookingResponse)
async def get_booking_by_id(booking_id: uuid.UUID, session: SessionDependency) -> BookingResponse:
    return await get_booking(session, booking_id)
