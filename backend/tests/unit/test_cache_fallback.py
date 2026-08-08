import pytest
from redis.exceptions import ConnectionError

import app.common.cache as cache_module
from app.catalog.schemas import MovieListResponse

pytestmark = pytest.mark.asyncio(loop_scope="session")


class UnavailableRedis:
    async def get(self, _key: str) -> None:
        raise ConnectionError("Redis is unavailable")


async def test_redis_failure_falls_back_to_loader(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cache_module, "_client", UnavailableRedis())
    monkeypatch.setattr(cache_module, "_disabled_until", 0.0)
    loader_calls = 0

    async def loader() -> MovieListResponse:
        nonlocal loader_calls
        loader_calls += 1
        return MovieListResponse(movies=[])

    response = await cache_module.get_or_set_model(
        "cinemaseat:test:unavailable",
        MovieListResponse,
        10,
        loader,
    )

    assert response.movies == []
    assert loader_calls == 1
