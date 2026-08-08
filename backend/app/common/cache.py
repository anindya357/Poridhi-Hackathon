import asyncio
import logging
import time
import uuid
from collections.abc import Awaitable, Callable, Iterable
from typing import Any, TypeVar, cast

from pydantic import BaseModel, ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.config import get_settings

logger = logging.getLogger("cinemaseat.cache")
ModelT = TypeVar("ModelT", bound=BaseModel)

_client: Redis | None = None
_disabled_until = 0.0
_RELEASE_LOCK_SCRIPT = """
if redis.call('get', KEYS[1]) == ARGV[1] then
  return redis.call('del', KEYS[1])
end
return 0
"""


def cache_key(namespace: str, *parts: object) -> str:
    settings = get_settings()
    suffix = ":".join(str(part) for part in parts)
    return f"{settings.cache_key_prefix}:v1:{namespace}" + (f":{suffix}" if suffix else "")


def movie_list_cache_key() -> str:
    return cache_key("movies")


def movie_showtimes_cache_key(movie_id: uuid.UUID) -> str:
    return cache_key("movie-showtimes", movie_id)


def seat_map_cache_key(showtime_id: uuid.UUID) -> str:
    return cache_key("seat-map", showtime_id)


def get_cache_client() -> Redis:
    global _client
    if _client is None:
        settings = get_settings()
        _client = Redis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=settings.redis_socket_timeout_seconds,
            socket_timeout=settings.redis_socket_timeout_seconds,
            max_connections=settings.redis_max_connections,
            health_check_interval=30,
        )
    return _client


def cache_is_enabled() -> bool:
    settings = get_settings()
    return (
        settings.cache_enabled and time.monotonic() >= _disabled_until and bool(settings.redis_url)
    )


def mark_cache_unavailable(operation: str, error: RedisError) -> None:
    global _disabled_until
    settings = get_settings()
    was_available = time.monotonic() >= _disabled_until
    _disabled_until = time.monotonic() + settings.cache_failure_cooldown_seconds
    if was_available:
        logger.warning(
            "redis_cache_unavailable",
            extra={
                "event": "redis_cache_unavailable",
                "operation": operation,
                "error_type": type(error).__name__,
                "cooldown_seconds": settings.cache_failure_cooldown_seconds,
            },
        )


async def get_cached_model(key: str, model_type: type[ModelT]) -> ModelT | None:
    if not cache_is_enabled():
        return None
    try:
        value = await get_cache_client().get(key)
    except RedisError as error:
        mark_cache_unavailable("get", error)
        return None
    if value is None:
        return None
    try:
        return model_type.model_validate_json(value)
    except (ValidationError, ValueError):
        logger.warning(
            "redis_cache_entry_invalid",
            extra={"event": "redis_cache_entry_invalid", "cache_key": key},
        )
        await delete_cache_keys(key)
        return None


async def set_cached_model(key: str, value: BaseModel, ttl_seconds: int) -> None:
    if ttl_seconds <= 0 or not cache_is_enabled():
        return
    try:
        await get_cache_client().set(key, value.model_dump_json(), ex=ttl_seconds)
    except RedisError as error:
        mark_cache_unavailable("set", error)


async def delete_cache_keys(*keys: str) -> None:
    if not keys or not cache_is_enabled():
        return
    try:
        await get_cache_client().delete(*keys)
    except RedisError as error:
        mark_cache_unavailable("delete", error)


async def invalidate_seat_maps(showtime_ids: Iterable[uuid.UUID]) -> None:
    keys = tuple(seat_map_cache_key(showtime_id) for showtime_id in set(showtime_ids))
    await delete_cache_keys(*keys)


async def _acquire_lock(lock_key: str, token: str) -> bool | None:
    if not cache_is_enabled():
        return None
    settings = get_settings()
    try:
        acquired = await get_cache_client().set(
            lock_key,
            token,
            nx=True,
            px=max(1, int(settings.cache_lock_ttl_seconds * 1000)),
        )
    except RedisError as error:
        mark_cache_unavailable("lock", error)
        return None
    return bool(acquired)


async def _release_lock(lock_key: str, token: str) -> None:
    if not cache_is_enabled():
        return
    try:
        command = get_cache_client().eval(_RELEASE_LOCK_SCRIPT, 1, lock_key, token)
        await cast(Awaitable[Any], command)
    except RedisError as error:
        mark_cache_unavailable("unlock", error)


async def get_or_set_model(
    key: str,
    model_type: type[ModelT],
    ttl_seconds: int,
    loader: Callable[[], Awaitable[ModelT]],
) -> ModelT:
    """Cache-aside loader with a short distributed lock to coalesce cold-cache misses."""
    if ttl_seconds <= 0 or not cache_is_enabled():
        return await loader()

    cached = await get_cached_model(key, model_type)
    if cached is not None:
        return cached

    lock_key = f"{key}:lock"
    token = uuid.uuid4().hex
    acquired = await _acquire_lock(lock_key, token)
    if acquired is None:
        return await loader()
    if acquired:
        try:
            # The entry may have appeared between the first GET and lock acquisition.
            cached = await get_cached_model(key, model_type)
            if cached is not None:
                return cached
            loaded = await loader()
            await set_cached_model(key, loaded, ttl_seconds)
            return loaded
        finally:
            await _release_lock(lock_key, token)

    settings = get_settings()
    deadline = time.monotonic() + settings.cache_wait_timeout_seconds
    while time.monotonic() < deadline and cache_is_enabled():
        await asyncio.sleep(0.025)
        cached = await get_cached_model(key, model_type)
        if cached is not None:
            return cached

    # Favor availability if a loader or its lock outlives the small wait budget.
    loaded = await loader()
    await set_cached_model(key, loaded, ttl_seconds)
    return loaded


async def clear_cache_namespace() -> None:
    """Delete only CinemaSeat cache keys; intended for tests and local operations."""
    if not cache_is_enabled():
        return
    client = get_cache_client()
    pattern = f"{get_settings().cache_key_prefix}:*"
    try:
        keys = [key async for key in client.scan_iter(match=pattern, count=200)]
        if keys:
            await client.delete(*keys)
    except RedisError as error:
        mark_cache_unavailable("clear", error)


async def close_cache() -> None:
    global _client, _disabled_until
    client = _client
    _client = None
    _disabled_until = 0.0
    if client is not None:
        await client.aclose()
