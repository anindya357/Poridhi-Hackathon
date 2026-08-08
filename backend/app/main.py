from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.bookings.router import router as bookings_router
from app.catalog.router import router as catalog_router
from app.common.cache import close_cache
from app.common.errors import register_exception_handlers
from app.common.logging import configure_logging
from app.config import get_settings
from app.db import engine
from app.health.router import router as health_router
from app.otp.router import router as otp_router
from app.payments.callback_router import router as payment_callbacks_router
from app.payments.router import router as payments_router
from app.showtimes.router import router as showtimes_router


@asynccontextmanager
async def lifespan(_application: FastAPI) -> AsyncIterator[None]:
    yield
    await close_cache()
    await engine.dispose()


def create_app() -> FastAPI:
    configure_logging()
    settings = get_settings()
    application = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if settings.app_env != "production" else None,
        redoc_url=None,
    )
    register_exception_handlers(application)
    application.include_router(health_router)
    application.include_router(catalog_router)
    application.include_router(showtimes_router)
    application.include_router(bookings_router)
    application.include_router(otp_router)
    application.include_router(payments_router)
    application.include_router(payment_callbacks_router)
    return application


app = create_app()
