import uuid
from datetime import datetime

from pydantic import BaseModel


class MovieSummary(BaseModel):
    id: uuid.UUID
    title: str
    duration_minutes: int | None
    poster_url: str | None


class MovieListResponse(BaseModel):
    movies: list[MovieSummary]


class ShowtimeSummary(BaseModel):
    id: uuid.UUID
    starts_at: datetime
    screen_id: uuid.UUID
    screen_name: str
    theatre_id: uuid.UUID
    theatre_name: str
    theatre_location: str


class MovieShowtimesResponse(BaseModel):
    movie: MovieSummary
    showtimes: list[ShowtimeSummary]
