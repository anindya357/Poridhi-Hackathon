import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.cache import get_or_set_model, seat_map_cache_key
from app.config import get_settings
from app.db import get_session
from app.showtimes.schemas import HoldRequest, HoldResponse, SeatMapResponse
from app.showtimes.service import create_hold, get_seat_map

router = APIRouter(prefix="/api/v1/showtimes", tags=["showtimes"])
SessionDependency = Annotated[AsyncSession, Depends(get_session)]


@router.get("/{showtime_id}/seats", response_model=SeatMapResponse)
async def get_showtime_seats(showtime_id: uuid.UUID, session: SessionDependency) -> SeatMapResponse:
    settings = get_settings()
    return await get_or_set_model(
        seat_map_cache_key(showtime_id),
        SeatMapResponse,
        settings.seat_map_cache_ttl_seconds,
        lambda: get_seat_map(session, showtime_id),
    )


@router.post(
    "/{showtime_id}/holds",
    response_model=HoldResponse,
    status_code=status.HTTP_201_CREATED,
)
async def hold_showtime_seat(
    showtime_id: uuid.UUID,
    payload: HoldRequest,
    session: SessionDependency,
) -> HoldResponse:
    return await create_hold(session, showtime_id, payload.seat_id)
