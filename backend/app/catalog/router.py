import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.schemas import MovieListResponse, MovieShowtimesResponse
from app.catalog.service import list_movie_showtimes, list_movies
from app.common.cache import (
    get_or_set_model,
    movie_list_cache_key,
    movie_showtimes_cache_key,
)
from app.config import get_settings
from app.db import get_session

router = APIRouter(prefix="/api/v1/movies", tags=["catalog"])
SessionDependency = Annotated[AsyncSession, Depends(get_session)]


@router.get("", response_model=MovieListResponse)
async def get_movies(session: SessionDependency) -> MovieListResponse:
    settings = get_settings()
    return await get_or_set_model(
        movie_list_cache_key(),
        MovieListResponse,
        settings.catalog_cache_ttl_seconds,
        lambda: list_movies(session),
    )


@router.get("/{movie_id}/showtimes", response_model=MovieShowtimesResponse)
async def get_movie_showtimes(
    movie_id: uuid.UUID, session: SessionDependency
) -> MovieShowtimesResponse:
    settings = get_settings()
    return await get_or_set_model(
        movie_showtimes_cache_key(movie_id),
        MovieShowtimesResponse,
        settings.showtime_cache_ttl_seconds,
        lambda: list_movie_showtimes(session, movie_id),
    )
