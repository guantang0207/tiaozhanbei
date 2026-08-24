"""Database-backed document processing pipeline.

This module is the boundary between an algorithm implementation and business
storage.  Algorithm authors only implement ``KnowledgeExtractor``; they do not
write SQLAlchemy models directly.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import socket
import threading
import uuid
from collections.abc import Sequence
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import delete, exists, func, select, update
from sqlalchemy.orm import Session, aliased, selectinload

from app.algorithms import registry
from app.algorithms.contracts import (
    AlgorithmNotConfigured,
    ChunkLocator,
    ChunkReference,
    CourseInput,
    ExtractedChunk,
    ExtractionResult,
    KnowledgePointOutput,
    LearnerState,
    MaterialInput,
    PlanningContext,
    PracticePlanResult,
    QuestionOptionOutput,
    QuestionOutput,
    VariantConstraints,
    VariantGenerationResult,
)
from app.algorithms.spark_questions import SparkConfigurationError
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.jobs import enqueue_unique_job, finish_job
from app.models import (
    AlgorithmJob,
    Course,
    KnowledgePoint,
    KnowledgePointChunk,
    KnowledgePointRelation,
    Material,
    Question,
    QuestionKnowledgePoint,
    QuestionSourceChunk,
    SourceChunk,
    StudyPlan,
    Submission,
    Task,
)

logger = logging.getLogger(__name__)
WORKER_INSTANCE_ID = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
PLANNING_PAYLOAD_FIELDS = frozenset(
    {"mode", "knowledgePointKeys", "plannedFor", "previousTaskId"}
)
PREVIOUS_STEMS_PER_POINT = 20


class JobInputError(ValueError):
    """The job cannot run until required business input exists."""


class JobLeaseLost(RuntimeError):
    """The current worker no longer owns the job and must discard its result."""


def utc_now() -> datetime:
    return datetime.now(UTC)


def _failure_details(kind: str, error: Exception) -> tuple[int, str, bool]:
    if isinstance(error, SparkConfigurationError):
        return 7001, str(error), False
    if isinstance(error, AlgorithmNotConfigured):
        return 7001, "算法尚未配置", False
    if isinstance(error, JobInputError):
        code = 5003 if kind == "variant_generation" else 3010
        return code, str(error), False
    if isinstance(error, TimeoutError):
        return 7003, "算法任务执行超时", True
    if isinstance(error, ValueError):
        code = 4008 if kind == "knowledge_extraction" else 7007
        return code, "算法返回结果未通过契约校验", False
    return 7002, "算法任务执行失败，可稍后重试", True


def _retry_delay(attempt_count: int) -> int:
    settings = get_settings()
    base_delay = min(
        settings.job_retry_max_seconds,
        settings.job_retry_base_seconds * (2 ** max(attempt_count - 1, 0)),
    )
    jitter_ceiling = max(1, round(base_delay * settings.job_retry_jitter_ratio))
    return min(settings.job_retry_max_seconds, base_delay + secrets.randbelow(jitter_ceiling + 1))


@contextmanager
def job_lease_heartbeat(job_id: str, worker_id: str):
    settings = get_settings()
    stop = threading.Event()

    def renew() -> None:
        while not stop.wait(settings.worker_heartbeat_seconds):
            try:
                with SessionLocal() as heartbeat_db:
                    job = heartbeat_db.get(AlgorithmJob, job_id)
                    if job is None or job.status != "running" or job.worker_id != worker_id:
                        return
                    now = utc_now()
                    job.heartbeat_at = now
                    job.lease_expires_at = now + timedelta(seconds=settings.job_lease_seconds)
                    heartbeat_db.commit()
            except Exception:
                logger.exception("failed to renew algorithm job lease", extra={"jobId": job_id})

    thread = threading.Thread(target=renew, name=f"job-heartbeat-{job_id[:8]}", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=1)


def _refresh_owned_job(db: Session, *, job_id: str, worker_id: str) -> AlgorithmJob:
    db.expire_all()
    job = db.get(AlgorithmJob, job_id)
    if job is None or job.status != "running" or job.worker_id != worker_id:
        raise JobLeaseLost(f"algorithm job lease lost: {job_id}")
    return job


def enqueue_extraction_job(
    db: Session, *, course_id: str, material_ids: Sequence[str]
) -> AlgorithmJob:
    """Create one extraction job per exact material batch."""

    normalized_ids = list(dict.fromkeys(material_ids))
    if not normalized_ids:
        raise ValueError("knowledge extraction requires at least one material")
    fingerprint = hashlib.sha256(
        "\x1f".join(sorted(normalized_ids)).encode("utf-8")
    ).hexdigest()[:24]
    job, _ = enqueue_unique_job(
        db,
        kind="knowledge_extraction",
        course_id=course_id,
        payload={"materialIds": normalized_ids},
        dedup_key=f"knowledge_extraction:course:{course_id}:materials:{fingerprint}",
    )
    return job


def _follow_up_task_lock_statement(task: Task):
    return (
        select(Task)
        .where(Task.id == task.id, Task.course_id == task.course_id)
        .with_for_update()
    )


def lock_task_for_follow_up(db: Session, task: Task) -> Task | None:
    return db.scalar(_follow_up_task_lock_statement(task))


def follow_up_dedup_key(
    *, course_id: str, point_key: str, task_id: str, next_round: int
) -> str:
    identity = "\x1f".join((course_id, point_key, task_id, str(next_round)))
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    return f"practice_planning:follow_up:{digest}"


def task_is_complete(db: Session, task: Task, user_id: str) -> bool:
    """Return whether this user has progress submissions for every root question."""

    total_questions = db.scalar(
        select(func.count(Question.id)).where(
            Question.task_id == task.id,
            Question.course_id == task.course_id,
            Question.parent_question_id.is_(None),
        )
    ) or 0
    if not total_questions:
        return False
    completed_questions = db.scalar(
        select(func.count(func.distinct(Submission.question_id)))
        .join(Question, Question.id == Submission.question_id)
        .where(
            Submission.task_id == task.id,
            Submission.course_id == task.course_id,
            Submission.user_id == user_id,
            Submission.counts_for_progress.is_(True),
            Question.task_id == task.id,
            Question.course_id == task.course_id,
            Question.parent_question_id.is_(None),
        )
    ) or 0
    return completed_questions >= total_questions


def enqueue_follow_up_if_needed(
    db: Session, task: Task, user_id: str, *, task_locked: bool = False
) -> AlgorithmJob | None:
    """Queue one next-day round for an unmastered, unambiguous primary task point."""

    if not task_locked:
        locked_task = lock_task_for_follow_up(db, task)
        if locked_task is None:
            return None
        task = locked_task
    if not task_is_complete(db, task, user_id):
        return None
    primary_points = list(
        db.scalars(
            select(KnowledgePoint)
            .join(
                QuestionKnowledgePoint,
                QuestionKnowledgePoint.knowledge_point_id == KnowledgePoint.id,
            )
            .join(Question, Question.id == QuestionKnowledgePoint.question_id)
            .where(
                Question.task_id == task.id,
                Question.course_id == task.course_id,
                Question.parent_question_id.is_(None),
                QuestionKnowledgePoint.is_primary.is_(True),
                KnowledgePoint.course_id == task.course_id,
                KnowledgePoint.is_active.is_(True),
            )
            .distinct()
            .order_by(KnowledgePoint.id)
        ).all()
    )
    if len(primary_points) != 1:
        return None
    primary_point = primary_points[0]
    if primary_point.proficiency >= 3:
        return None
    point_key = primary_point.algorithm_key or primary_point.id
    existing_jobs = db.scalars(
        select(AlgorithmJob)
        .where(
            AlgorithmJob.kind == "practice_planning",
            AlgorithmJob.course_id == task.course_id,
        )
        .order_by(AlgorithmJob.created_at)
    ).all()
    for existing in existing_jobs:
        payload = existing.input_payload or {}
        if (
            isinstance(payload, dict)
            and existing.status in {"pending", "running", "completed"}
            and payload.get("mode") == "follow_up"
            and payload.get("previousTaskId") == task.id
        ):
            return existing
    job, _ = enqueue_unique_job(
        db,
        kind="practice_planning",
        course_id=task.course_id,
        payload={
            "mode": "follow_up",
            "knowledgePointKeys": [point_key],
            "plannedFor": (date.today() + timedelta(days=1)).isoformat(),
            "previousTaskId": task.id,
        },
        dedup_key=follow_up_dedup_key(
            course_id=task.course_id,
            point_key=point_key,
            task_id=task.id,
            next_round=task.round + 1,
        ),
    )
    return job


def claim_next_extraction_job(db: Session) -> AlgorithmJob | None:
    """Atomically claim one job; PostgreSQL workers use SKIP LOCKED."""

    now = utc_now()
    settings = get_settings()
    expired_jobs = list(
        db.scalars(
            select(AlgorithmJob)
            .where(
                AlgorithmJob.kind == "knowledge_extraction",
                AlgorithmJob.status == "running",
                AlgorithmJob.lease_expires_at.is_not(None),
                AlgorithmJob.lease_expires_at < now,
            )
            .with_for_update(skip_locked=True)
        ).all()
    )
    for expired in expired_jobs:
        exhausted = expired.attempt_count >= expired.max_attempts
        expired.status = "failed" if exhausted else "pending"
        expired.stage = "failed" if exhausted else "retry_wait"
        expired.progress = 100 if exhausted else 0
        expired.error = (
            "任务执行进程中断，且已达到最大重试次数"
            if exhausted
            else "任务执行进程中断，等待自动恢复"
        )
        expired.error_code = 7002
        expired.finished_at = now if exhausted else None
        expired.available_at = None if exhausted else now
        expired.worker_id = None
        expired.heartbeat_at = None
        expired.lease_expires_at = None
        if exhausted:
            expired.active_dedup_key = None
        material_ids = expired.input_payload.get("materialIds", [])
        for material in db.scalars(select(Material).where(Material.id.in_(material_ids))).all():
            material.processing_status = "failed" if exhausted else "queued"
            material.failure_reason = expired.error if exhausted else None
    running_job = aliased(AlgorithmJob)
    job = db.scalar(
        select(AlgorithmJob)
        .where(
            AlgorithmJob.kind == "knowledge_extraction",
            AlgorithmJob.status == "pending",
            AlgorithmJob.attempt_count < AlgorithmJob.max_attempts,
            (AlgorithmJob.available_at.is_(None) | (AlgorithmJob.available_at <= now)),
            ~exists(
                select(running_job.id).where(
                    running_job.kind == "knowledge_extraction",
                    running_job.course_id == AlgorithmJob.course_id,
                    running_job.status == "running",
                )
            ),
        )
        .order_by(AlgorithmJob.created_at)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if job is None:
        db.commit()
        return None
    job.status = "running"
    job.stage = "preparing_input"
    job.progress = 5
    job.attempt_count += 1
    job.started_at = now
    job.error = None
    job.error_code = None
    job.worker_id = WORKER_INSTANCE_ID
    job.heartbeat_at = now
    job.lease_expires_at = now + timedelta(seconds=settings.job_lease_seconds)
    db.commit()
    return job


def _load_job_materials(db: Session, job: AlgorithmJob) -> tuple[Course, list[Material]]:
    if not job.course_id:
        raise ValueError("extraction job has no course_id")
    course = db.get(Course, job.course_id)
    if course is None:
        raise ValueError("course no longer exists")
    material_ids = job.input_payload.get("materialIds", [])
    if not material_ids:
        raise ValueError("extraction job has no materials")
    materials = list(
        db.scalars(
            select(Material)
            .where(Material.course_id == course.id, Material.id.in_(material_ids))
            .order_by(Material.created_at)
        ).all()
    )
    if len(materials) != len(set(material_ids)):
        raise ValueError("one or more job materials no longer exist")
    return course, materials


def build_extraction_input(
    db: Session, job: AlgorithmJob
) -> tuple[CourseInput, list[MaterialInput]]:
    course, materials = _load_job_materials(db, job)
    return (
        CourseInput(id=course.id, name=course.name, goal=course.goal),
        [
            MaterialInput(
                material_id=item.id,
                name=item.original_name,
                path=item.storage_path,
                content_type=item.content_type,
                size_bytes=item.size_bytes,
                checksum_sha256=item.checksum_sha256,
            )
            for item in materials
        ],
    )


def _upsert_knowledge_points(
    db: Session, *, job: AlgorithmJob, result: ExtractionResult
) -> dict[str, KnowledgePoint]:
    assert job.course_id
    existing = {
        point.algorithm_key: point
        for point in db.scalars(
            select(KnowledgePoint).where(
                KnowledgePoint.course_id == job.course_id,
                KnowledgePoint.algorithm_key.is_not(None),
            )
        ).all()
        if point.algorithm_key
    }
    returned_keys = {item.key for item in result.knowledge_points}
    for key, point in existing.items():
        if key not in returned_keys:
            point.is_active = False

    point_by_key: dict[str, KnowledgePoint] = {}
    for item in result.knowledge_points:
        point = existing.get(item.key)
        if point is None:
            # Adopt a seed/legacy point with the same name so the old unique
            # constraint and existing proficiency history are preserved.
            point = db.scalar(
                select(KnowledgePoint).where(
                    KnowledgePoint.course_id == job.course_id,
                    KnowledgePoint.name == item.name,
                )
            )
        if point is None:
            point = KnowledgePoint(course_id=job.course_id, name=item.name)
            db.add(point)
        elif point.source_job_id and point.source_job_id != job.id:
            point.version += 1
        point.algorithm_key = item.key
        point.name = item.name
        point.description = item.summary
        point.level = item.level
        point.importance = item.importance
        point.difficulty = item.difficulty
        point.tags = item.tags
        point.is_active = True
        point.source_job_id = job.id
        point_by_key[item.key] = point

    db.flush()
    for item in result.knowledge_points:
        point_by_key[item.key].parent_id = (
            point_by_key[item.parent_key].id if item.parent_key else None
        )
    return point_by_key


def persist_extraction_result(
    db: Session, *, job: AlgorithmJob, result: ExtractionResult
) -> AlgorithmJob:
    """Persist a validated algorithm result and advance the pipeline atomically."""

    if job.kind != "knowledge_extraction" or not job.course_id:
        raise ValueError("job is not a course knowledge-extraction job")
    material_ids = set(job.input_payload.get("materialIds", []))
    if {chunk.material_id for chunk in result.chunks} - material_ids:
        raise ValueError("algorithm returned chunks for materials outside this job")
    returned_material_ids = [item.material_id for item in result.materials]
    if len(returned_material_ids) != len(set(returned_material_ids)):
        raise ValueError("algorithm returned duplicate material summaries")
    if set(returned_material_ids) - material_ids:
        raise ValueError("algorithm returned summaries for materials outside this job")

    db.execute(
        update(SourceChunk)
        .where(SourceChunk.course_id == job.course_id, SourceChunk.is_active.is_(True))
        .values(is_active=False)
    )
    chunk_by_key: dict[str, SourceChunk] = {}
    for item in result.chunks:
        chunk = SourceChunk(
            job_id=job.id,
            course_id=job.course_id,
            material_id=item.material_id,
            external_key=item.key,
            position=item.order,
            content=item.content,
            page_start=item.locator.page_start,
            page_end=item.locator.page_end,
            heading_path=item.locator.heading_path,
            char_count=item.char_count,
            token_count=item.token_count,
            content_hash=item.content_hash,
            language=item.language,
            extra_metadata=item.metadata,
        )
        db.add(chunk)
        chunk_by_key[item.key] = chunk
    db.flush()

    point_by_key = _upsert_knowledge_points(db, job=job, result=result)
    db.execute(
        delete(KnowledgePointChunk).where(
            KnowledgePointChunk.knowledge_point_id.in_(
                [point.id for point in point_by_key.values()]
            )
        )
    )
    for item in result.knowledge_points:
        for reference in item.chunk_refs:
            db.add(
                KnowledgePointChunk(
                    knowledge_point_id=point_by_key[item.key].id,
                    chunk_id=chunk_by_key[reference.chunk_key].id,
                    relevance=reference.relevance,
                )
            )

    db.execute(
        delete(KnowledgePointRelation).where(KnowledgePointRelation.course_id == job.course_id)
    )
    for item in result.relations:
        db.add(
            KnowledgePointRelation(
                course_id=job.course_id,
                source_id=point_by_key[item.source_key].id,
                target_id=point_by_key[item.target_key].id,
                type=item.type,
                weight=item.weight,
                description=item.description,
                source_job_id=job.id,
            )
        )

    material_result = {item.material_id: item for item in result.materials}
    _, materials = _load_job_materials(db, job)
    for material in materials:
        pages = [
            chunk.page_end
            for chunk in chunk_by_key.values()
            if chunk.material_id == material.id and chunk.page_end is not None
        ]
        material.processing_status = "processed"
        material.failure_reason = None
        material.processed_at = utc_now()
        material.page_count = (
            material_result[material.id].page_count
            if material.id in material_result
            else max(pages, default=None)
        )

    next_job, _ = enqueue_unique_job(
        db,
        kind="practice_planning",
        course_id=job.course_id,
        payload={"mode": "initial"},
    )
    job.status = "completed"
    job.stage = "persisted"
    job.progress = 100
    job.finished_at = utc_now()
    job.error = None
    job.error_code = None
    finish_job(job)
    job.output_payload = {
        "schemaVersion": result.schema_version,
        "chunkCount": len(result.chunks),
        "knowledgePointCount": len(result.knowledge_points),
        "relationCount": len(result.relations),
        "warnings": result.warnings,
        "nextJobId": next_job.id,
    }
    db.commit()
    return job


def fail_extraction_job(db: Session, *, job_id: str, error: Exception) -> AlgorithmJob:
    db.rollback()
    job = db.get(AlgorithmJob, job_id)
    if job is None:
        raise ValueError("algorithm job no longer exists") from error
    error_code, public_error, retryable = _failure_details("knowledge_extraction", error)
    can_retry = retryable and job.attempt_count < job.max_attempts
    logger.error("document extraction job %s failed", job_id, exc_info=error)
    job.status = "pending" if can_retry else "failed"
    job.stage = "retry_wait" if can_retry else "failed"
    job.progress = 0 if can_retry else 100
    job.error = public_error
    job.error_code = error_code
    job.finished_at = None if can_retry else utc_now()
    job.lease_expires_at = None
    job.heartbeat_at = None
    job.worker_id = None
    if can_retry:
        job.available_at = utc_now() + timedelta(seconds=_retry_delay(job.attempt_count))
    else:
        finish_job(job)
    if job.course_id:
        material_ids = job.input_payload.get("materialIds", [])
        for material in db.scalars(select(Material).where(Material.id.in_(material_ids))).all():
            material.processing_status = "queued" if can_retry else "failed"
            material.failure_reason = None if can_retry else job.error
    db.commit()
    return job


def run_one_extraction_job(db: Session) -> AlgorithmJob | None:
    """Claim, execute and persist one job. Safe to call from multiple workers."""

    job = claim_next_extraction_job(db)
    if job is None:
        return None
    worker_id = job.worker_id or WORKER_INSTANCE_ID
    try:
        course, files = build_extraction_input(db, job)
        for material in db.scalars(
            select(Material).where(Material.id.in_(job.input_payload.get("materialIds", [])))
        ).all():
            material.processing_status = "processing"
        job.stage = "algorithm_running"
        job.progress = 20
        db.commit()
        with job_lease_heartbeat(job.id, worker_id):
            result = registry.knowledge_extractor.extract_and_split(files=files, course=course)
        result = ExtractionResult.model_validate(result)
        job = _refresh_owned_job(db, job_id=job.id, worker_id=worker_id)
        job.stage = "persisting"
        job.progress = 85
        return persist_extraction_result(db, job=job, result=result)
    except JobLeaseLost:
        db.rollback()
        logger.warning("discarded extraction result after lease loss job=%s", job.id)
        return db.get(AlgorithmJob, job.id)
    except Exception as exc:  # worker boundary: persist a safe failure state
        return fail_extraction_job(db, job_id=job.id, error=exc)


def point_as_contract(point: KnowledgePoint) -> KnowledgePointOutput:
    """Build the planning-algorithm DTO from persisted evidence."""

    return KnowledgePointOutput(
        key=point.algorithm_key or point.id,
        name=point.name,
        summary=point.description or point.name,
        level=point.level,
        importance=point.importance,
        difficulty=point.difficulty,
        tags=point.tags,
        chunk_refs=[
            ChunkReference(chunk_key=link.chunk.external_key, relevance=link.relevance)
            for link in point.chunk_links
            if link.chunk.is_active
        ],
    )


def chunk_as_contract(chunk: SourceChunk) -> ExtractedChunk:
    return ExtractedChunk(
        key=chunk.external_key,
        material_id=chunk.material_id,
        order=chunk.position,
        content=chunk.content,
        locator=ChunkLocator(
            page_start=chunk.page_start,
            page_end=chunk.page_end,
            heading_path=chunk.heading_path,
        ),
        char_count=chunk.char_count,
        token_count=chunk.token_count,
        content_hash=chunk.content_hash,
        language=chunk.language,
        metadata=chunk.extra_metadata,
    )


def _claim_next_job(db: Session, *, kind: str) -> AlgorithmJob | None:
    now = utc_now()
    db.execute(
        update(AlgorithmJob)
        .where(
            AlgorithmJob.kind == kind,
            AlgorithmJob.status == "running",
            AlgorithmJob.lease_expires_at.is_not(None),
            AlgorithmJob.lease_expires_at < now,
            AlgorithmJob.attempt_count >= AlgorithmJob.max_attempts,
        )
        .values(
            status="failed",
            stage="failed",
            progress=100,
            error="任务执行进程中断，且已达到最大重试次数",
            error_code=7002,
            finished_at=now,
            active_dedup_key=None,
            available_at=None,
            lease_expires_at=None,
            heartbeat_at=None,
            worker_id=None,
        )
    )
    db.execute(
        update(AlgorithmJob)
        .where(
            AlgorithmJob.kind == kind,
            AlgorithmJob.status == "running",
            AlgorithmJob.lease_expires_at.is_not(None),
            AlgorithmJob.lease_expires_at < now,
            AlgorithmJob.attempt_count < AlgorithmJob.max_attempts,
        )
        .values(
            status="pending",
            stage="retry_wait",
            progress=0,
            available_at=now,
            lease_expires_at=None,
            heartbeat_at=None,
            worker_id=None,
            error="任务执行进程中断，已自动恢复",
            error_code=7002,
        )
    )
    settings = get_settings()
    job = db.scalar(
        select(AlgorithmJob)
        .where(
            AlgorithmJob.kind == kind,
            AlgorithmJob.status == "pending",
            AlgorithmJob.attempt_count < AlgorithmJob.max_attempts,
            (AlgorithmJob.available_at.is_(None) | (AlgorithmJob.available_at <= now)),
        )
        .order_by(AlgorithmJob.created_at)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if job is None:
        db.commit()
        return None
    job.status = "running"
    job.stage = "preparing_input"
    job.progress = 5
    job.attempt_count += 1
    job.started_at = now
    job.error = None
    job.error_code = None
    job.worker_id = WORKER_INSTANCE_ID
    job.heartbeat_at = now
    job.lease_expires_at = now + timedelta(seconds=settings.job_lease_seconds)
    db.commit()
    return job


def claim_next_planning_job(db: Session) -> AlgorithmJob | None:
    return _claim_next_job(db, kind="practice_planning")


def claim_next_variant_job(db: Session) -> AlgorithmJob | None:
    return _claim_next_job(db, kind="variant_generation")


def build_planning_input(
    db: Session, job: AlgorithmJob
) -> tuple[
    CourseInput,
    list[KnowledgePointOutput],
    list[ExtractedChunk],
    LearnerState,
    PlanningContext,
]:
    if not job.course_id:
        raise JobInputError("规划任务缺少课程")
    course = db.get(Course, job.course_id)
    if course is None:
        raise JobInputError("课程已不存在")
    payload = job.input_payload or {}
    if not isinstance(payload, dict):
        raise JobInputError("规划任务 payload 必须是对象")
    unknown_fields = set(payload) - PLANNING_PAYLOAD_FIELDS
    if unknown_fields:
        raise JobInputError(f"规划任务包含不支持的字段: {', '.join(sorted(unknown_fields))}")
    mode = payload.get("mode", "initial")
    if mode not in {"initial", "follow_up"}:
        raise JobInputError("规划模式必须是 initial 或 follow_up")

    all_points = list(
        db.scalars(
            select(KnowledgePoint)
            .options(
                selectinload(KnowledgePoint.chunk_links).selectinload(KnowledgePointChunk.chunk)
            )
            .where(
                KnowledgePoint.course_id == course.id,
                KnowledgePoint.is_active.is_(True),
            )
            .order_by(KnowledgePoint.level, KnowledgePoint.created_at)
        ).all()
    )
    point_by_key = {point.algorithm_key or point.id: point for point in all_points}
    if mode == "follow_up":
        requested_keys = payload.get("knowledgePointKeys")
        if (
            not isinstance(requested_keys, list)
            or not requested_keys
            or any(not isinstance(key, str) or not key for key in requested_keys)
        ):
            raise JobInputError("续题任务必须提供非空 knowledgePointKeys")
        target_keys = list(dict.fromkeys(requested_keys))
        unknown_points = set(target_keys) - point_by_key.keys()
        if unknown_points:
            raise JobInputError("续题知识点不属于当前课程或已失效")
        planned_for = payload.get("plannedFor")
        if not isinstance(planned_for, str):
            raise JobInputError("续题任务必须提供 plannedFor 日期")
        try:
            planned_start = date.fromisoformat(planned_for)
        except ValueError as error:
            raise JobInputError("续题任务 plannedFor 日期格式无效") from error
        previous_task_id = payload.get("previousTaskId")
        if not isinstance(previous_task_id, str) or not previous_task_id:
            raise JobInputError("续题任务必须提供 previousTaskId")
        previous_task = db.get(Task, previous_task_id)
        if previous_task is None or previous_task.course_id != course.id:
            raise JobInputError("续题的上一任务不属于当前课程")
        points = [point_by_key[key] for key in target_keys]
        rounds = {key: previous_task.round + 1 for key in target_keys}
    else:
        points = all_points
        target_keys = [point.algorithm_key or point.id for point in points]
        planned_start = date.today()
        rounds = {key: 1 for key in target_keys}

    selected_chunk_ids = {
        link.chunk_id
        for point in points
        for link in point.chunk_links
        if link.chunk.is_active
    }
    chunks = list(
        db.scalars(
            select(SourceChunk)
            .where(
                SourceChunk.course_id == course.id,
                SourceChunk.is_active.is_(True),
                SourceChunk.id.in_(selected_chunk_ids),
            )
            .order_by(SourceChunk.material_id, SourceChunk.position)
        ).all()
    )
    if not points or not chunks:
        raise JobInputError("课程尚无已提取的知识点和资料片段")
    point_contracts = [point_as_contract(point) for point in points]
    if any(not point.chunk_refs for point in point_contracts):
        raise JobInputError("知识点缺少可追溯的资料片段")
    learner_state = LearnerState(
        proficiencies={point.algorithm_key or point.id: point.proficiency for point in points}
    )
    previous_stems = {key: [] for key in target_keys}
    if points:
        key_by_id = {point.id: point.algorithm_key or point.id for point in points}
        historical_questions = db.execute(
            select(QuestionKnowledgePoint.knowledge_point_id, Question.question)
            .join(Question, Question.id == QuestionKnowledgePoint.question_id)
            .where(
                Question.course_id == course.id,
                QuestionKnowledgePoint.is_primary.is_(True),
                QuestionKnowledgePoint.knowledge_point_id.in_(key_by_id),
            )
            .order_by(Question.created_at.desc(), Question.id.desc())
        ).all()
        for point_id, stem in historical_questions:
            key = key_by_id[point_id]
            if len(previous_stems[key]) < PREVIOUS_STEMS_PER_POINT:
                previous_stems[key].append(stem)
    context = PlanningContext(
        mode=mode,
        target_knowledge_point_keys=target_keys,
        planned_start=planned_start,
        rounds=rounds,
        previous_stems=previous_stems,
    )
    return (
        CourseInput(id=course.id, name=course.name, goal=course.goal),
        point_contracts,
        [chunk_as_contract(chunk) for chunk in chunks],
        learner_state,
        context,
    )


def _question_answer(answer: str | list[str]) -> str:
    if isinstance(answer, str):
        return answer
    return json.dumps(answer, ensure_ascii=False)


def _question_options(options: list[QuestionOptionOutput] | None) -> list[dict] | None:
    if options is None:
        return None
    return [option.model_dump(by_alias=True) for option in options]


def _replace_question_links(
    db: Session,
    *,
    question: Question,
    point_keys: list[str],
    chunk_keys: list[str],
    point_by_key: dict[str, KnowledgePoint],
    chunk_by_key: dict[str, SourceChunk],
) -> None:
    unknown_points = set(point_keys) - point_by_key.keys()
    unknown_chunks = set(chunk_keys) - chunk_by_key.keys()
    if unknown_points or unknown_chunks:
        raise ValueError("算法题目引用了未知的知识点或资料片段")
    db.execute(
        delete(QuestionKnowledgePoint).where(QuestionKnowledgePoint.question_id == question.id)
    )
    db.execute(delete(QuestionSourceChunk).where(QuestionSourceChunk.question_id == question.id))
    for index, key in enumerate(point_keys):
        db.add(
            QuestionKnowledgePoint(
                question_id=question.id,
                knowledge_point_id=point_by_key[key].id,
                is_primary=index == 0,
                weight=1.0,
            )
        )
    for key in chunk_keys:
        db.add(QuestionSourceChunk(question_id=question.id, chunk_id=chunk_by_key[key].id))


def _persist_question(
    db: Session,
    *,
    job: AlgorithmJob,
    item: QuestionOutput,
    task_id: str | None,
    parent_question_id: str | None,
    position: int,
    point_by_key: dict[str, KnowledgePoint],
    chunk_by_key: dict[str, SourceChunk],
) -> Question:
    assert job.course_id
    unknown_points = set(item.knowledge_point_keys) - point_by_key.keys()
    unknown_chunks = set(item.source_chunk_keys) - chunk_by_key.keys()
    if unknown_points or unknown_chunks:
        raise ValueError("算法题目引用了未知的知识点或资料片段")
    question = db.scalar(
        select(Question).where(
            Question.course_id == job.course_id,
            Question.algorithm_key == item.key,
            Question.source_job_id == job.id,
        )
    )
    if question is None:
        conflicting_question = db.scalar(
            select(Question.id).where(
                Question.course_id == job.course_id,
                Question.algorithm_key == item.key,
            )
        )
        if conflicting_question is not None:
            raise ValueError("算法题目键与其他规划结果冲突")
        question = Question(course_id=job.course_id, question=item.question, answer="")
        db.add(question)
    question.task_id = task_id
    question.parent_question_id = parent_question_id
    question.position = position
    question.type = item.type
    question.question = item.question
    question.options = _question_options(item.options)
    question.answer = _question_answer(item.answer)
    question.hint = item.hint
    question.explanation = item.explanation
    question.difficulty = item.difficulty
    question.estimated_seconds = item.estimated_seconds
    question.algorithm_key = item.key
    question.variant_strategy = item.variant_strategy
    question.source_job_id = job.id
    question.knowledge_points = [point_by_key[key].name for key in item.knowledge_point_keys]
    db.flush()
    _replace_question_links(
        db,
        question=question,
        point_keys=item.knowledge_point_keys,
        chunk_keys=item.source_chunk_keys,
        point_by_key=point_by_key,
        chunk_by_key=chunk_by_key,
    )
    return question


def _validate_follow_up_planning_result(
    db: Session,
    *,
    job: AlgorithmJob,
    payload: dict,
    result: PracticePlanResult,
) -> None:
    requested_keys = payload.get("knowledgePointKeys")
    if (
        not isinstance(requested_keys, list)
        or len(requested_keys) != 1
        or not isinstance(requested_keys[0], str)
        or not requested_keys[0]
    ):
        raise ValueError("续题规划必须且只能指定一个目标知识点")
    planned_for = payload.get("plannedFor")
    if not isinstance(planned_for, str):
        raise ValueError("续题规划缺少 plannedFor")
    try:
        expected_date = date.fromisoformat(planned_for)
    except ValueError as error:
        raise ValueError("续题规划 plannedFor 日期格式无效") from error
    previous_task_id = payload.get("previousTaskId")
    if not isinstance(previous_task_id, str) or not previous_task_id:
        raise ValueError("续题规划缺少 previousTaskId")
    previous_task = db.get(Task, previous_task_id)
    if previous_task is None or previous_task.course_id != job.course_id:
        raise ValueError("续题规划的上一任务不属于当前课程")
    if len(result.stages) != 1 or len(result.tasks) != 1:
        raise ValueError("续题规划结果必须恰好包含一个阶段和一个任务")

    target_keys = requested_keys
    stage = result.stages[0]
    task = result.tasks[0]
    if stage.knowledge_point_keys != target_keys:
        raise ValueError("续题规划阶段与目标知识点不匹配")
    if task.knowledge_point_keys != target_keys:
        raise ValueError("续题规划任务与目标知识点不匹配")
    if any(question.knowledge_point_keys != target_keys for question in task.questions):
        raise ValueError("续题规划题目与目标知识点不匹配")
    if task.planned_for != expected_date:
        raise ValueError("续题规划任务日期与 payload 不匹配")
    if task.round != previous_task.round + 1:
        raise ValueError("续题规划任务轮次必须是上一任务轮次加一")


def persist_planning_result(
    db: Session, *, job: AlgorithmJob, result: PracticePlanResult
) -> AlgorithmJob:
    if job.kind != "practice_planning" or not job.course_id:
        raise ValueError("job is not a course planning job")
    points = list(
        db.scalars(
            select(KnowledgePoint).where(
                KnowledgePoint.course_id == job.course_id,
                KnowledgePoint.is_active.is_(True),
            )
        ).all()
    )
    chunks = list(
        db.scalars(
            select(SourceChunk).where(
                SourceChunk.course_id == job.course_id,
                SourceChunk.is_active.is_(True),
            )
        ).all()
    )
    point_by_key = {point.algorithm_key or point.id: point for point in points}
    chunk_by_key = {chunk.external_key: chunk for chunk in chunks}

    payload = job.input_payload or {}
    mode = payload.get("mode", "initial") if isinstance(payload, dict) else "initial"
    if mode not in {"initial", "follow_up"}:
        raise ValueError("规划模式必须是 initial 或 follow_up")

    # Validate all cross-record references before changing task/question state.
    question_keys = [question.key for task in result.tasks for question in task.questions]
    if len(question_keys) != len(set(question_keys)):
        raise ValueError("算法规划结果中的题目 key 必须全局唯一")
    for stage in result.stages:
        if set(stage.knowledge_point_keys) - point_by_key.keys():
            raise ValueError("算法阶段引用了未知的知识点")
    for item in result.tasks:
        if set(item.knowledge_point_keys) - point_by_key.keys():
            raise ValueError("算法任务引用了未知的知识点")
        if set(item.source_chunk_keys) - chunk_by_key.keys():
            raise ValueError("算法任务引用了未知的资料片段")
        for question in item.questions:
            if set(question.knowledge_point_keys) - point_by_key.keys():
                raise ValueError("算法题目引用了未知的知识点或资料片段")
            if set(question.source_chunk_keys) - chunk_by_key.keys():
                raise ValueError("算法题目引用了未知的知识点或资料片段")
    if mode == "follow_up":
        _validate_follow_up_planning_result(db, job=job, payload=payload, result=result)

    if mode == "initial":
        superseded_tasks = list(
            db.scalars(
                select(Task)
                .where(
                    Task.course_id == job.course_id,
                    Task.status == "pending",
                    Task.source_job_id.is_not(None),
                    Task.source_job_id != job.id,
                    ~exists(select(Submission.id).where(Submission.task_id == Task.id)),
                )
                .order_by(Task.position)
            ).all()
        )
        max_position = (
            db.scalar(select(func.max(Task.position)).where(Task.course_id == job.course_id))
            or 0
        )
        for offset, task in enumerate(superseded_tasks, start=1):
            task.status = "archived"
            task.position = max_position + offset
            task.algorithm_key = None
            for old_question in db.scalars(
                select(Question).where(Question.task_id == task.id)
            ).all():
                old_question.algorithm_key = None
        db.flush()

    task_by_key = {
        task.algorithm_key: task
        for task in db.scalars(
            select(Task).where(
                Task.course_id == job.course_id,
                Task.algorithm_key.is_not(None),
                Task.source_job_id == job.id,
            )
        ).all()
        if task.algorithm_key
    }
    occupied_positions = set(
        db.scalars(select(Task.position).where(Task.course_id == job.course_id)).all()
    )
    next_position = (
        db.scalar(
            select(func.max(Task.position)).where(
                Task.course_id == job.course_id,
                Task.status != "archived",
            )
        )
        or -1
    ) + 1
    question_ids: list[str] = []
    for item in result.tasks:
        task = task_by_key.get(item.key)
        if task is None:
            conflicting_task = db.scalar(
                select(Task.id).where(
                    Task.course_id == job.course_id,
                    Task.algorithm_key == item.key,
                )
            )
            if conflicting_task is not None:
                raise ValueError("算法任务键与其他规划结果冲突")
            while next_position in occupied_positions:
                next_position += 1
            task = Task(
                course_id=job.course_id,
                chapter=item.title,
                position=next_position,
            )
            db.add(task)
            occupied_positions.add(next_position)
            next_position += 1
        task.chapter = item.title
        task.status = "pending"
        task.target_questions = item.target_question_count
        task.planned_for = item.planned_for
        task.round = item.round
        task.algorithm_key = item.key
        task.source_job_id = job.id
        db.flush()
        for question_position, question_item in enumerate(item.questions):
            question = _persist_question(
                db,
                job=job,
                item=question_item,
                task_id=task.id,
                parent_question_id=None,
                position=question_position,
                point_by_key=point_by_key,
                chunk_by_key=chunk_by_key,
            )
            question_ids.append(question.id)

    latest_version = (
        db.scalar(select(func.max(StudyPlan.version)).where(StudyPlan.course_id == job.course_id))
        or 0
    )
    stages = []
    for stage in result.stages:
        point_names = [point_by_key[key].name for key in stage.knowledge_point_keys]
        stages.append(
            {
                "key": stage.key,
                "week": f"第{stage.order}阶段",
                "title": stage.title,
                "description": stage.description,
                "points": point_names,
                "questions": stage.target_question_count,
                "duration": f"{stage.estimated_minutes}分钟",
                "status": "pending",
                "progress": 0,
            }
        )
    plan = StudyPlan(
        course_id=job.course_id,
        version=latest_version + 1,
        status="completed",
        stages=stages,
        source_job_id=job.id,
    )
    db.add(plan)
    db.flush()
    job.status = "completed"
    job.stage = "persisted"
    job.progress = 100
    job.finished_at = utc_now()
    job.error = None
    job.error_code = None
    finish_job(job)
    job.output_payload = {
        "schemaVersion": result.schema_version,
        "planId": plan.id,
        "stageCount": len(result.stages),
        "taskCount": len(result.tasks),
        "questionCount": len(question_ids),
        "warnings": result.warnings,
    }
    db.commit()
    return job


def build_variant_input(
    db: Session, job: AlgorithmJob
) -> tuple[QuestionOutput, int, VariantConstraints]:
    if not job.question_id or not job.course_id:
        raise JobInputError("变式任务缺少原题")
    question = db.scalar(
        select(Question)
        .options(
            selectinload(Question.knowledge_point_links).selectinload(
                QuestionKnowledgePoint.knowledge_point
            ),
            selectinload(Question.source_chunk_links).selectinload(QuestionSourceChunk.chunk),
        )
        .where(Question.id == job.question_id, Question.course_id == job.course_id)
    )
    if question is None:
        raise JobInputError("原题已不存在")
    point_keys = [
        link.knowledge_point.algorithm_key or link.knowledge_point.id
        for link in question.knowledge_point_links
    ]
    chunk_keys = [link.chunk.external_key for link in question.source_chunk_links]
    if not point_keys or not chunk_keys:
        raise JobInputError("原题缺少知识点或资料溯源，不能生成变式")
    answer: str | list[str] = question.answer
    if question.type == "multiple_choice":
        try:
            decoded = json.loads(question.answer)
            if isinstance(decoded, list):
                answer = [str(item) for item in decoded]
        except json.JSONDecodeError:
            pass
    contract = QuestionOutput(
        key=question.id,
        type=question.type,
        question=question.question,
        options=question.options,
        answer=answer,
        hint=question.hint,
        explanation=question.explanation,
        knowledge_point_keys=point_keys,
        source_chunk_keys=chunk_keys,
        difficulty=question.difficulty,
        estimated_seconds=question.estimated_seconds,
        chapter=question.task.chapter if question.task else None,
    )
    count = int(job.input_payload.get("count", 3))
    count = max(1, min(count, 10))
    return (
        contract,
        count,
        VariantConstraints.model_validate(job.input_payload.get("constraints") or {}),
    )


def persist_variant_result(
    db: Session, *, job: AlgorithmJob, result: VariantGenerationResult
) -> AlgorithmJob:
    if job.kind != "variant_generation" or not job.course_id or not job.question_id:
        raise ValueError("job is not a question variant-generation job")
    original = db.get(Question, job.question_id)
    if original is None or original.course_id != job.course_id:
        raise JobInputError("原题已不存在")
    points = list(
        db.scalars(select(KnowledgePoint).where(KnowledgePoint.course_id == job.course_id)).all()
    )
    chunks = list(
        db.scalars(select(SourceChunk).where(SourceChunk.course_id == job.course_id)).all()
    )
    point_by_key = {point.algorithm_key or point.id: point for point in points}
    chunk_by_key = {chunk.external_key: chunk for chunk in chunks}
    variant_ids = []
    for item in result.variants:
        variant = _persist_question(
            db,
            job=job,
            item=item,
            task_id=original.task_id,
            parent_question_id=original.id,
            position=original.position,
            point_by_key=point_by_key,
            chunk_by_key=chunk_by_key,
        )
        variant_ids.append(variant.id)
    job.status = "completed"
    job.stage = "persisted"
    job.progress = 100
    job.finished_at = utc_now()
    job.error = None
    job.error_code = None
    finish_job(job)
    job.output_payload = {
        "schemaVersion": result.schema_version,
        "originalQuestionId": original.id,
        "variantIds": variant_ids,
        "generatedCount": len(variant_ids),
        "warnings": result.warnings,
    }
    db.commit()
    return job


def fail_algorithm_job(db: Session, *, job_id: str, error: Exception) -> AlgorithmJob:
    db.rollback()
    job = db.get(AlgorithmJob, job_id)
    if job is None:
        raise ValueError("algorithm job no longer exists") from error
    error_code, public_error, retryable = _failure_details(job.kind, error)
    can_retry = retryable and job.attempt_count < job.max_attempts
    logger.error("algorithm job %s failed", job_id, exc_info=error)
    job.status = "pending" if can_retry else "failed"
    job.stage = "retry_wait" if can_retry else "failed"
    job.progress = 0 if can_retry else 100
    job.error = public_error
    job.error_code = error_code
    job.finished_at = None if can_retry else utc_now()
    job.lease_expires_at = None
    job.heartbeat_at = None
    job.worker_id = None
    if can_retry:
        job.available_at = utc_now() + timedelta(seconds=_retry_delay(job.attempt_count))
    else:
        finish_job(job)
    db.commit()
    return job


def run_one_planning_job(db: Session) -> AlgorithmJob | None:
    job = claim_next_planning_job(db)
    if job is None:
        return None
    worker_id = job.worker_id or WORKER_INSTANCE_ID
    try:
        course, points, chunks, learner_state, context = build_planning_input(db, job)
        job.stage = "algorithm_running"
        job.progress = 20
        db.commit()
        with job_lease_heartbeat(job.id, worker_id):
            result = registry.practice_planner.generate(
                course=course,
                knowledge_points=points,
                chunks=chunks,
                learner_state=learner_state,
                context=context,
            )
        result = PracticePlanResult.model_validate(result)
        job = _refresh_owned_job(db, job_id=job.id, worker_id=worker_id)
        job.stage = "persisting"
        job.progress = 85
        db.commit()
        return persist_planning_result(db, job=job, result=result)
    except JobLeaseLost:
        db.rollback()
        logger.warning("discarded planning result after lease loss job=%s", job.id)
        return db.get(AlgorithmJob, job.id)
    except Exception as exc:
        return fail_algorithm_job(db, job_id=job.id, error=exc)


def run_one_variant_job(db: Session) -> AlgorithmJob | None:
    job = claim_next_variant_job(db)
    if job is None:
        return None
    worker_id = job.worker_id or WORKER_INSTANCE_ID
    try:
        question, count, constraints = build_variant_input(db, job)
        job.stage = "algorithm_running"
        job.progress = 20
        db.commit()
        with job_lease_heartbeat(job.id, worker_id):
            result = registry.variant_generator.generate(
                question=question,
                count=count,
                constraints=constraints,
            )
        result = VariantGenerationResult.model_validate(result)
        job = _refresh_owned_job(db, job_id=job.id, worker_id=worker_id)
        job.stage = "persisting"
        job.progress = 85
        db.commit()
        return persist_variant_result(db, job=job, result=result)
    except JobLeaseLost:
        db.rollback()
        logger.warning("discarded variant result after lease loss job=%s", job.id)
        return db.get(AlgorithmJob, job.id)
    except Exception as exc:
        return fail_algorithm_job(db, job_id=job.id, error=exc)
