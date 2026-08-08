import asyncio
import logging
import os
import signal
import socket
import time
import uuid

import httpx

from app.bookings.cleanup import cleanup_expired_holds
from app.common.cache import close_cache
from app.common.logging import configure_logging
from app.config import get_settings
from app.db import SessionFactory, engine
from app.jobs.service import recover_stale_jobs
from app.payments.gateway import PaymentGatewayClient
from app.payments.worker import process_next_job

logger = logging.getLogger("cinemaseat.worker")


async def run_cleanup_cycle() -> None:
    async with SessionFactory() as session:
        result = await cleanup_expired_holds(session)
    if result.released_seats or result.expired_bookings:
        logger.info(
            "expired_holds_cleaned",
            extra={
                "event": "expired_holds_cleaned",
                "released_seats": result.released_seats,
                "expired_bookings": result.expired_bookings,
            },
        )


async def run_worker(stop_event: asyncio.Event | None = None) -> None:
    settings = get_settings()
    shutdown = stop_event or asyncio.Event()
    worker_id = settings.worker_id or (
        f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    )
    logger.info(
        "worker_started",
        extra={
            "event": "worker_started",
            "hold_cleanup_interval_seconds": settings.hold_cleanup_interval_seconds,
            "job_poll_interval_seconds": settings.job_poll_interval_seconds,
            "worker_id": worker_id,
        },
    )
    timeout = httpx.Timeout(
        connect=settings.gateway_connect_timeout_seconds,
        read=settings.gateway_read_timeout_seconds,
        write=settings.gateway_read_timeout_seconds,
        pool=settings.gateway_connect_timeout_seconds,
    )
    last_cleanup = 0.0
    last_recovery = 0.0
    try:
        async with httpx.AsyncClient(timeout=timeout) as http_client:
            gateway = PaymentGatewayClient(
                http_client=http_client,
                base_url=settings.gateway_url,
                callback_url=settings.payment_callback_url,
                mock_mode=settings.gateway_mock_mode,
            )
            while not shutdown.is_set():
                monotonic_now = time.monotonic()
                if monotonic_now - last_cleanup >= settings.hold_cleanup_interval_seconds:
                    try:
                        await run_cleanup_cycle()
                    except Exception:
                        logger.exception(
                            "hold_cleanup_failed",
                            extra={"event": "hold_cleanup_failed"},
                        )
                    last_cleanup = monotonic_now

                recovery_interval = min(settings.job_stale_after_seconds / 2, 30)
                if monotonic_now - last_recovery >= recovery_interval:
                    recovered = await recover_stale_jobs()
                    if recovered:
                        logger.warning(
                            "stale_jobs_recovered",
                            extra={
                                "event": "stale_jobs_recovered",
                                "count": recovered,
                            },
                        )
                    last_recovery = monotonic_now

                processed = await process_next_job(gateway, worker_id)
                if not processed:
                    try:
                        await asyncio.wait_for(
                            shutdown.wait(),
                            timeout=settings.job_poll_interval_seconds,
                        )
                    except TimeoutError:
                        pass
    finally:
        await close_cache()
        await engine.dispose()


async def run_until_stopped() -> None:
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for shutdown_signal in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(shutdown_signal, stop_event.set)
        except NotImplementedError:
            # Windows console shutdown is handled by KeyboardInterrupt below.
            pass
    await run_worker(stop_event)


def main() -> None:
    configure_logging()
    try:
        asyncio.run(run_until_stopped())
    except KeyboardInterrupt:
        pass
    finally:
        logger.info("worker_stopped", extra={"event": "worker_stopped"})


if __name__ == "__main__":
    main()
