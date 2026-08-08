import asyncio
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update

from app.catalog.models import Movie
from app.catalog.schemas import MovieListResponse
from app.common.cache import (
    cache_key,
    clear_cache_namespace,
    delete_cache_keys,
    get_cache_client,
    get_or_set_model,
    movie_list_cache_key,
    seat_map_cache_key,
)
from app.db import SessionFactory
from app.main import app
from scripts.seed import LOAD_TEST_SHOWTIME_ID
from tests.integration.test_catalog_and_holds import reset_seat, seat_id_for

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def test_catalog_response_is_served_from_redis_until_invalidated() -> None:
    await clear_cache_namespace()
    client = get_cache_client()
    assert await client.ping()

    async with SessionFactory() as session:
        movie = await session.scalar(select(Movie).order_by(Movie.id).limit(1))
        assert movie is not None
        movie_id = movie.id
        original_duration = movie.duration_minutes
    changed_duration = (original_duration or 90) + 1

    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as http_client:
            first = (await http_client.get("/api/v1/movies")).json()
            assert await client.exists(movie_list_cache_key()) == 1
            first_movie = next(item for item in first["movies"] if item["id"] == str(movie_id))

            async with SessionFactory.begin() as session:
                await session.execute(
                    update(Movie)
                    .where(Movie.id == movie_id)
                    .values(duration_minutes=changed_duration)
                )

            cached = (await http_client.get("/api/v1/movies")).json()
            cached_movie = next(item for item in cached["movies"] if item["id"] == str(movie_id))
            assert cached_movie["duration_minutes"] == first_movie["duration_minutes"]

            await delete_cache_keys(movie_list_cache_key())
            refreshed = (await http_client.get("/api/v1/movies")).json()
            refreshed_movie = next(
                item for item in refreshed["movies"] if item["id"] == str(movie_id)
            )
            assert refreshed_movie["duration_minutes"] == changed_duration
    finally:
        async with SessionFactory.begin() as session:
            await session.execute(
                update(Movie).where(Movie.id == movie_id).values(duration_minutes=original_duration)
            )
        await clear_cache_namespace()


async def test_concurrent_cold_cache_misses_are_coalesced() -> None:
    await clear_cache_namespace()
    key = cache_key("stampede-test", uuid.uuid4())
    loader_calls = 0

    async def loader() -> MovieListResponse:
        nonlocal loader_calls
        loader_calls += 1
        await asyncio.sleep(0.1)
        return MovieListResponse(movies=[])

    responses = await asyncio.gather(
        *(get_or_set_model(key, MovieListResponse, 10, loader) for _ in range(30))
    )

    assert loader_calls == 1
    assert all(response.movies == [] for response in responses)
    await delete_cache_keys(key)


async def test_successful_hold_invalidates_cached_seat_map() -> None:
    seat_id = await seat_id_for("A6")
    await reset_seat(seat_id)
    await clear_cache_namespace()
    client = get_cache_client()
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as http_client:
            first = await http_client.get(f"/api/v1/showtimes/{LOAD_TEST_SHOWTIME_ID}/seats")
            assert first.status_code == 200
            assert await client.exists(seat_map_cache_key(LOAD_TEST_SHOWTIME_ID)) == 1

            held = await http_client.post(
                f"/api/v1/showtimes/{LOAD_TEST_SHOWTIME_ID}/holds",
                json={"seat_id": str(seat_id)},
            )
            assert held.status_code == 201
            assert await client.exists(seat_map_cache_key(LOAD_TEST_SHOWTIME_ID)) == 0

            refreshed = (
                await http_client.get(f"/api/v1/showtimes/{LOAD_TEST_SHOWTIME_ID}/seats")
            ).json()
            target = next(seat for seat in refreshed["seats"] if seat["seat_id"] == str(seat_id))
            assert target["status"] == "HELD"
    finally:
        await reset_seat(seat_id)
        await clear_cache_namespace()
