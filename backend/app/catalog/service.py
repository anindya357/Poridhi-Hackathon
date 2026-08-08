import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.models import Movie, Screen, Theatre
from app.catalog.schemas import (
    MovieListResponse,
    MovieShowtimesResponse,
    MovieSummary,
    ShowtimeSummary,
)
from app.common.errors import ApiError
from app.showtimes.models import Showtime


async def list_movies(session: AsyncSession) -> MovieListResponse:
    movies = (await session.scalars(select(Movie).order_by(Movie.title))).all()
    return MovieListResponse(
        movies=[
            MovieSummary(
                id=movie.id,
                title=movie.title,
                duration_minutes=movie.duration_minutes,
                poster_url=movie.poster_url,
            )
            for movie in movies
        ]
    )


async def list_movie_showtimes(
    session: AsyncSession, movie_id: uuid.UUID
) -> MovieShowtimesResponse:
    movie = await session.get(Movie, movie_id)
    if movie is None:
        raise ApiError(404, "MOVIE_NOT_FOUND", "The requested movie does not exist.")

    statement = (
        select(
            Showtime.id,
            Showtime.starts_at,
            Screen.id.label("screen_id"),
            Screen.name.label("screen_name"),
            Theatre.id.label("theatre_id"),
            Theatre.name.label("theatre_name"),
            Theatre.location.label("theatre_location"),
        )
        .join(Screen, Screen.id == Showtime.screen_id)
        .join(Theatre, Theatre.id == Screen.theatre_id)
        .where(Showtime.movie_id == movie_id)
        .order_by(Showtime.starts_at)
    )
    rows = (await session.execute(statement)).all()
    return MovieShowtimesResponse(
        movie=MovieSummary(
            id=movie.id,
            title=movie.title,
            duration_minutes=movie.duration_minutes,
            poster_url=movie.poster_url,
        ),
        showtimes=[ShowtimeSummary.model_validate(row._mapping) for row in rows],
    )
