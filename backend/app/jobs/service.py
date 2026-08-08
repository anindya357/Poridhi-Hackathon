import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, literal, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.enums import JobStatus, JobType
from app.config import get_settings
from app.db import SessionFactory
from app.jobs.models import Job


@dataclass(frozen=True)
class ClaimedJob:
    id: uuid.UUID
    type: JobType
    payload: dict[str, Any]
    attempts: int
    worker_id: str


@dataclass(frozen=True)
class RetryResult:
    will_retry: bool
    attempts: int
    delay_seconds: int | None


def enqueue_job(
    session: AsyncSession,
    job_type: JobType,
    payload: dict[str, Any],
) -> Job:
    job = Job(
        id=uuid.uuid4(),
        type=job_type.value,
        payload=payload,
        status=JobStatus.PENDING.value,
        attempts=0,
        next_attempt_at=func.now(),
    )
    session.add(job)
    return job


async def claim_next_job(worker_id: str) -> ClaimedJob | None:
    async with SessionFactory.begin() as session:
        job = await session.scalar(
            select(Job)
            .where(
                Job.status == JobStatus.PENDING.value,
                Job.next_attempt_at <= func.now(),
            )
            .order_by(Job.next_attempt_at, Job.created_at)
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if job is None:
            return None
        job.status = JobStatus.RUNNING.value
        job.attempts += 1
        job.locked_at = func.now()
        job.locked_by = worker_id
        job.last_error = None
        await session.flush()
        return ClaimedJob(
            id=job.id,
            type=JobType(job.type),
            payload=dict(job.payload),
            attempts=job.attempts,
            worker_id=worker_id,
        )


async def complete_job(job_id: uuid.UUID, worker_id: str) -> bool:
    async with SessionFactory.begin() as session:
        completed_id = await session.scalar(
            update(Job)
            .where(
                Job.id == job_id,
                Job.status == JobStatus.RUNNING.value,
                Job.locked_by == worker_id,
            )
            .values(
                status=JobStatus.DONE.value,
                locked_at=None,
                locked_by=None,
                last_error=None,
                updated_at=func.now(),
            )
            .returning(Job.id)
        )
    return completed_id is not None


async def fail_job(job_id: uuid.UUID, worker_id: str, error: str) -> bool:
    async with SessionFactory.begin() as session:
        failed_id = await session.scalar(
            update(Job)
            .where(
                Job.id == job_id,
                Job.status == JobStatus.RUNNING.value,
                Job.locked_by == worker_id,
            )
            .values(
                status=JobStatus.FAILED.value,
                locked_at=None,
                locked_by=None,
                last_error=error[:2000],
                updated_at=func.now(),
            )
            .returning(Job.id)
        )
    return failed_id is not None


async def schedule_job_retry(
    job_id: uuid.UUID,
    worker_id: str,
    error: str,
) -> RetryResult:
    settings = get_settings()
    async with SessionFactory.begin() as session:
        job = await session.scalar(
            select(Job)
            .where(
                Job.id == job_id,
                Job.status == JobStatus.RUNNING.value,
                Job.locked_by == worker_id,
            )
            .with_for_update()
        )
        if job is None:
            return RetryResult(will_retry=False, attempts=0, delay_seconds=None)

        if job.attempts >= settings.job_max_attempts:
            job.status = JobStatus.FAILED.value
            job.locked_at = None
            job.locked_by = None
            job.last_error = error[:2000]
            return RetryResult(
                will_retry=False,
                attempts=job.attempts,
                delay_seconds=None,
            )

        delay_index = min(job.attempts, len(settings.job_retry_delays_seconds) - 1)
        delay_seconds = settings.job_retry_delays_seconds[delay_index]
        job.status = JobStatus.PENDING.value
        job.locked_at = None
        job.locked_by = None
        job.last_error = error[:2000]
        job.next_attempt_at = func.now() + literal(delay_seconds) * text("INTERVAL '1 second'")
        return RetryResult(
            will_retry=True,
            attempts=job.attempts,
            delay_seconds=delay_seconds,
        )


async def recover_stale_jobs(stale_after_seconds: int | None = None) -> int:
    stale_seconds = stale_after_seconds or get_settings().job_stale_after_seconds
    stale_before = func.now() - literal(stale_seconds) * text("INTERVAL '1 second'")
    async with SessionFactory.begin() as session:
        recovered_ids = (
            await session.scalars(
                update(Job)
                .where(
                    Job.status == JobStatus.RUNNING.value,
                    Job.locked_at <= stale_before,
                )
                .values(
                    status=JobStatus.PENDING.value,
                    locked_at=None,
                    locked_by=None,
                    next_attempt_at=func.now(),
                    last_error="Recovered stale worker lease.",
                    updated_at=func.now(),
                )
                .returning(Job.id)
            )
        ).all()
    return len(recovered_ids)
