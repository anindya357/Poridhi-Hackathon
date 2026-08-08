import asyncio
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from app.catalog.models import Movie, Screen, Seat, Theatre
from app.db import SessionFactory, engine
from app.showtimes.models import ShowSeat, Showtime

SEED_NAMESPACE = uuid.UUID("e8052327-d7c5-4d30-81ef-80d323976cce")


def seed_id(key: str) -> uuid.UUID:
    return uuid.uuid5(SEED_NAMESPACE, key)


LOAD_TEST_SHOWTIME_ID = seed_id("showtime:load-test-premiere")
LOAD_TEST_SEAT_ID = seed_id("seat:star-cineplex:screen-1:F:12")


async def insert_missing(session, model, rows: list[dict]) -> None:
    if not rows:
        return
    statement = insert(model).values(rows).on_conflict_do_nothing(index_elements=["id"])
    await session.execute(statement)


async def seed_database() -> None:
    movies = [
        {
            "id": seed_id("movie:dune-part-two"),
            "title": "Dune: Part Two",
            "duration_minutes": 166,
            "poster_url": None,
        },
        {
            "id": seed_id("movie:inside-out-two"),
            "title": "Inside Out 2",
            "duration_minutes": 96,
            "poster_url": None,
        },
        {
            "id": seed_id("movie:oppenheimer"),
            "title": "Oppenheimer",
            "duration_minutes": 180,
            "poster_url": None,
        },
    ]
    theatres = [
        {
            "id": seed_id("theatre:star-cineplex"),
            "name": "Star Cineplex",
            "location": "Bashundhara City, Dhaka",
        },
        {
            "id": seed_id("theatre:blockbuster"),
            "name": "Blockbuster Cinemas",
            "location": "Jamuna Future Park, Dhaka",
        },
    ]

    screens: list[dict] = []
    for theatre_slug in ("star-cineplex", "blockbuster"):
        for screen_number in (1, 2):
            screens.append(
                {
                    "id": seed_id(f"screen:{theatre_slug}:{screen_number}"),
                    "theatre_id": seed_id(f"theatre:{theatre_slug}"),
                    "name": f"Screen {screen_number}",
                }
            )

    seats: list[dict] = []
    for theatre_slug in ("star-cineplex", "blockbuster"):
        for screen_number in (1, 2):
            screen_key = f"{theatre_slug}:screen-{screen_number}"
            screen_id = seed_id(f"screen:{theatre_slug}:{screen_number}")
            for row_label in "ABCDEF":
                for seat_number in range(1, 13):
                    seats.append(
                        {
                            "id": seed_id(f"seat:{screen_key}:{row_label}:{seat_number}"),
                            "screen_id": screen_id,
                            "row_label": row_label,
                            "seat_number": seat_number,
                        }
                    )

    showtimes = [
        {
            "id": LOAD_TEST_SHOWTIME_ID,
            "movie_id": seed_id("movie:dune-part-two"),
            "screen_id": seed_id("screen:star-cineplex:1"),
            "starts_at": datetime(2035, 8, 8, 18, 0, tzinfo=timezone.utc),
        },
        {
            "id": seed_id("showtime:dune-2"),
            "movie_id": seed_id("movie:dune-part-two"),
            "screen_id": seed_id("screen:blockbuster:1"),
            "starts_at": datetime(2035, 8, 9, 14, 0, tzinfo=timezone.utc),
        },
        {
            "id": seed_id("showtime:inside-out-1"),
            "movie_id": seed_id("movie:inside-out-two"),
            "screen_id": seed_id("screen:star-cineplex:2"),
            "starts_at": datetime(2035, 8, 8, 11, 0, tzinfo=timezone.utc),
        },
        {
            "id": seed_id("showtime:inside-out-2"),
            "movie_id": seed_id("movie:inside-out-two"),
            "screen_id": seed_id("screen:blockbuster:2"),
            "starts_at": datetime(2035, 8, 9, 10, 30, tzinfo=timezone.utc),
        },
        {
            "id": seed_id("showtime:oppenheimer-1"),
            "movie_id": seed_id("movie:oppenheimer"),
            "screen_id": seed_id("screen:star-cineplex:1"),
            "starts_at": datetime(2035, 8, 10, 19, 30, tzinfo=timezone.utc),
        },
        {
            "id": seed_id("showtime:oppenheimer-2"),
            "movie_id": seed_id("movie:oppenheimer"),
            "screen_id": seed_id("screen:blockbuster:1"),
            "starts_at": datetime(2035, 8, 11, 19, 30, tzinfo=timezone.utc),
        },
    ]

    seats_by_screen: dict[uuid.UUID, list[dict]] = {}
    for seat in seats:
        seats_by_screen.setdefault(seat["screen_id"], []).append(seat)

    show_seats: list[dict] = []
    for showtime in showtimes:
        for seat in seats_by_screen[showtime["screen_id"]]:
            show_seats.append(
                {
                    "id": seed_id(f"show-seat:{showtime['id']}:{seat['id']}"),
                    "showtime_id": showtime["id"],
                    "seat_id": seat["id"],
                    "price_minor": 45000,
                    "currency": "BDT",
                    "status": "AVAILABLE",
                }
            )

    async with SessionFactory.begin() as session:
        await insert_missing(session, Movie, movies)
        await insert_missing(session, Theatre, theatres)
        await insert_missing(session, Screen, screens)
        await insert_missing(session, Seat, seats)
        await insert_missing(session, Showtime, showtimes)
        await insert_missing(session, ShowSeat, show_seats)

    async with SessionFactory() as session:
        counts = {
            "movies": await session.scalar(select(func.count()).select_from(Movie)),
            "theatres": await session.scalar(select(func.count()).select_from(Theatre)),
            "screens": await session.scalar(select(func.count()).select_from(Screen)),
            "seats": await session.scalar(select(func.count()).select_from(Seat)),
            "showtimes": await session.scalar(select(func.count()).select_from(Showtime)),
            "show_seats": await session.scalar(select(func.count()).select_from(ShowSeat)),
        }

    print("CinemaSeat seed complete:", counts)
    print(f"Load-test showtime: {LOAD_TEST_SHOWTIME_ID}")
    print(f"Load-test seat F12: {LOAD_TEST_SEAT_ID}")


async def main() -> None:
    try:
        await seed_database()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
