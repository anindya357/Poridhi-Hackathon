from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "CinemaSeat API"
    app_env: str = "development"
    api_host: str = "0.0.0.0"
    api_port: int = Field(default=8000, ge=1, le=65535)

    database_url: str = "postgresql+asyncpg://cinemaseat:cinemaseat@localhost:5433/cinemaseat"
    redis_url: str = "redis://localhost:6379/0"
    redis_socket_timeout_seconds: float = Field(default=0.05, gt=0)
    redis_max_connections: int = Field(default=50, gt=0)
    cache_enabled: bool = True
    cache_key_prefix: str = Field(default="cinemaseat", min_length=1)
    catalog_cache_ttl_seconds: int = Field(default=60, ge=0)
    showtime_cache_ttl_seconds: int = Field(default=30, ge=0)
    seat_map_cache_ttl_seconds: int = Field(default=1, ge=0)
    cache_lock_ttl_seconds: float = Field(default=2.0, gt=0)
    cache_wait_timeout_seconds: float = Field(default=0.25, ge=0)
    cache_failure_cooldown_seconds: float = Field(default=5.0, gt=0)
    gateway_url: str = "http://localhost:9000"
    gateway_mock_mode: str = "deterministic"
    gateway_secret: str = Field(default="z2p-2026-secret", min_length=1)
    gateway_connect_timeout_seconds: float = Field(default=2.0, gt=0)
    gateway_read_timeout_seconds: float = Field(default=5.0, gt=0)
    payment_callback_url: str = "http://host.docker.internal:8000/api/v1/payments/callback"

    hold_ttl_seconds: int = Field(default=120, gt=0)
    hold_cleanup_interval_seconds: float = Field(default=5.0, gt=0)
    otp_resend_cooldown_seconds: int = Field(default=30, ge=0)
    job_poll_interval_seconds: float = Field(default=2.0, gt=0)
    job_max_attempts: int = Field(default=5, gt=0)
    job_retry_delays_seconds: tuple[int, ...] = (0, 2, 5, 10, 30)
    job_stale_after_seconds: int = Field(default=60, gt=0)
    worker_id: str = ""

    @field_validator("gateway_url")
    @classmethod
    def strip_gateway_trailing_slash(cls, value: str) -> str:
        return value.rstrip("/")

    @field_validator("redis_url")
    @classmethod
    def validate_redis_url(cls, value: str) -> str:
        if not value.startswith(("redis://", "rediss://")):
            raise ValueError("Redis URL must use redis:// or rediss://.")
        return value

    @field_validator("cache_key_prefix")
    @classmethod
    def normalize_cache_key_prefix(cls, value: str) -> str:
        normalized = value.strip().strip(":")
        if not normalized:
            raise ValueError("Cache key prefix cannot be empty.")
        return normalized

    @field_validator("job_retry_delays_seconds", mode="before")
    @classmethod
    def parse_retry_delays(cls, value: object) -> object:
        if isinstance(value, str):
            return tuple(int(part.strip()) for part in value.split(",") if part.strip())
        return value

    @field_validator("job_retry_delays_seconds")
    @classmethod
    def validate_retry_delays(cls, value: tuple[int, ...]) -> tuple[int, ...]:
        if not value or any(delay < 0 for delay in value):
            raise ValueError("Job retry delays must contain non-negative values.")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
