from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import AlgorithmJob


def utc_now() -> datetime:
    return datetime.now(UTC)


def active_job_key(*, kind: str, course_id: str | None, question_id: str | None) -> str:
    if question_id:
        return f"{kind}:question:{question_id}"
    if course_id:
        return f"{kind}:course:{course_id}"
    raise ValueError("algorithm job requires a course or question scope")


def enqueue_unique_job(
    db: Session,
    *,
    kind: str,
    course_id: str | None = None,
    question_id: str | None = None,
    payload: dict | None = None,
    dedup_key: str | None = None,
) -> tuple[AlgorithmJob, bool]:
    """Create one active job per business scope, safe under concurrent writers."""

    dedup_key = dedup_key or active_job_key(
        kind=kind, course_id=course_id, question_id=question_id
    )
    existing = db.scalar(
        select(AlgorithmJob).where(AlgorithmJob.active_dedup_key == dedup_key)
    )
    if existing is not None:
        return existing, False

    job = AlgorithmJob(
        kind=kind,
        course_id=course_id,
        question_id=question_id,
        stage="queued",
        progress=0,
        input_payload=payload or {},
        active_dedup_key=dedup_key,
        available_at=utc_now(),
    )
    try:
        with db.begin_nested():
            db.add(job)
            db.flush()
    except IntegrityError:
        existing = db.scalar(
            select(AlgorithmJob).where(AlgorithmJob.active_dedup_key == dedup_key)
        )
        if existing is None:
            raise
        return existing, False
    return job, True


def finish_job(job: AlgorithmJob) -> None:
    job.active_dedup_key = None
    job.available_at = None
    job.lease_expires_at = None
    job.heartbeat_at = None
    job.worker_id = None
