from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def new_id() -> str:
    return str(uuid.uuid4())


def utc_now() -> datetime:
    return datetime.now(UTC)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class User(Base, TimestampMixin):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(80), default="用户001")
    email: Mapped[str | None] = mapped_column(String(320), unique=True, index=True, nullable=True)
    password_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    study_days: Mapped[int] = mapped_column(Integer, default=0)
    courses: Mapped[list[Course]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    auth_sessions: Mapped[list[AuthSession]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    idempotency_records: Mapped[list[IdempotencyRecord]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class AuthSession(Base, TimestampMixin):
    __tablename__ = "auth_sessions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    csrf_token_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    user: Mapped[User] = relationship(back_populates="auth_sessions")


class LoginFailure(Base):
    __tablename__ = "login_failures"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    source_ip_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    __table_args__ = (
        Index(
            "ix_login_failures_email_ip_occurred",
            "email_hash",
            "source_ip_hash",
            "occurred_at",
        ),
        Index("ix_login_failures_ip_occurred", "source_ip_hash", "occurred_at"),
    )


class Course(Base, TimestampMixin):
    __tablename__ = "courses"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(20))
    goal: Mapped[str] = mapped_column(String(200))
    study_seconds: Mapped[int] = mapped_column(Integer, default=0)
    user: Mapped[User] = relationship(back_populates="courses")
    tasks: Mapped[list[Task]] = relationship(
        back_populates="course", cascade="all, delete-orphan", order_by="Task.position"
    )
    materials: Mapped[list[Material]] = relationship(
        back_populates="course", cascade="all, delete-orphan"
    )
    knowledge_points: Mapped[list[KnowledgePoint]] = relationship(
        back_populates="course", cascade="all, delete-orphan"
    )
    plans: Mapped[list[StudyPlan]] = relationship(
        back_populates="course", cascade="all, delete-orphan"
    )


class Material(Base, TimestampMixin):
    __tablename__ = "materials"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    original_name: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(Integer)
    storage_path: Mapped[str] = mapped_column(String(500))
    checksum_sha256: Mapped[str] = mapped_column(String(64), index=True)
    processing_status: Mapped[str] = mapped_column(String(20), default="uploaded")
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    slot: Mapped[int] = mapped_column(Integer)
    course: Mapped[Course] = relationship(back_populates="materials")
    chunks: Mapped[list[SourceChunk]] = relationship(
        back_populates="material", cascade="all, delete-orphan"
    )
    __table_args__ = (UniqueConstraint("course_id", "slot", name="uq_material_course_slot"),)


class Task(Base, TimestampMixin):
    __tablename__ = "tasks"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    chapter: Mapped[str] = mapped_column(String(200))
    position: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    target_questions: Mapped[int] = mapped_column(Integer, default=5)
    planned_for: Mapped[date] = mapped_column(
        Date, default=date.today, server_default=text("CURRENT_DATE")
    )
    round: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"))
    algorithm_key: Mapped[str | None] = mapped_column(String(150), nullable=True)
    source_job_id: Mapped[str | None] = mapped_column(
        ForeignKey("algorithm_jobs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    course: Mapped[Course] = relationship(back_populates="tasks")
    questions: Mapped[list[Question]] = relationship(
        back_populates="task", cascade="all, delete-orphan"
    )
    __table_args__ = (
        UniqueConstraint("course_id", "position", name="uq_task_course_position"),
        UniqueConstraint("course_id", "algorithm_key", name="uq_task_course_algorithm_key"),
        Index("ix_tasks_course_planned_for", "course_id", "planned_for"),
    )


class KnowledgePoint(Base, TimestampMixin):
    __tablename__ = "knowledge_points"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(150))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    algorithm_key: Mapped[str | None] = mapped_column(String(150), nullable=True)
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("knowledge_points.id"), nullable=True)
    level: Mapped[int] = mapped_column(Integer, default=0)
    importance: Mapped[float] = mapped_column(Float, default=0.5)
    difficulty: Mapped[int] = mapped_column(Integer, default=1)
    tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    version: Mapped[int] = mapped_column(Integer, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    source_job_id: Mapped[str | None] = mapped_column(
        ForeignKey("algorithm_jobs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    proficiency: Mapped[int] = mapped_column(Integer, default=0)
    course: Mapped[Course] = relationship(back_populates="knowledge_points")
    chunk_links: Mapped[list[KnowledgePointChunk]] = relationship(
        back_populates="knowledge_point", cascade="all, delete-orphan"
    )
    outgoing_relations: Mapped[list[KnowledgePointRelation]] = relationship(
        foreign_keys="KnowledgePointRelation.source_id",
        back_populates="source",
        cascade="all, delete-orphan",
    )
    __table_args__ = (
        UniqueConstraint("course_id", "name", name="uq_point_course_name"),
        UniqueConstraint("course_id", "algorithm_key", name="uq_point_course_algorithm_key"),
    )


class Question(Base, TimestampMixin):
    __tablename__ = "questions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    task_id: Mapped[str | None] = mapped_column(
        ForeignKey("tasks.id", ondelete="SET NULL"), index=True
    )
    parent_question_id: Mapped[str | None] = mapped_column(
        ForeignKey("questions.id"), nullable=True, index=True
    )
    position: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    type: Mapped[str] = mapped_column(String(20), default="choice")
    question: Mapped[str] = mapped_column(Text)
    options: Mapped[list[dict] | None] = mapped_column(JSON, nullable=True)
    answer: Mapped[str] = mapped_column(Text)
    hint: Mapped[str] = mapped_column(Text, default="")
    explanation: Mapped[str] = mapped_column(Text, default="")
    difficulty: Mapped[int] = mapped_column(Integer, default=1)
    estimated_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    algorithm_key: Mapped[str | None] = mapped_column(String(150), nullable=True)
    variant_strategy: Mapped[str | None] = mapped_column(String(40), nullable=True)
    source_job_id: Mapped[str | None] = mapped_column(
        ForeignKey("algorithm_jobs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # 兼容现有前端；新的关联与溯源请使用 question_knowledge_points/question_source_chunks。
    knowledge_points: Mapped[list[str]] = mapped_column(JSON, default=list)
    task: Mapped[Task | None] = relationship(back_populates="questions")
    knowledge_point_links: Mapped[list[QuestionKnowledgePoint]] = relationship(
        back_populates="question", cascade="all, delete-orphan"
    )
    source_chunk_links: Mapped[list[QuestionSourceChunk]] = relationship(
        back_populates="question", cascade="all, delete-orphan"
    )
    __table_args__ = (
        UniqueConstraint("course_id", "algorithm_key", name="uq_question_course_algorithm_key"),
        Index("ix_questions_task_position", "task_id", "position"),
    )


class Submission(Base, TimestampMixin):
    __tablename__ = "submissions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    task_id: Mapped[str | None] = mapped_column(
        ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True
    )
    question_id: Mapped[str] = mapped_column(
        ForeignKey("questions.id", ondelete="CASCADE"), index=True
    )
    answer: Mapped[str] = mapped_column(Text)
    correct: Mapped[bool] = mapped_column(Boolean)
    counts_for_progress: Mapped[bool] = mapped_column(Boolean, default=True)
    used_hint: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false")
    )
    action: Mapped[str] = mapped_column(
        String(20), default="submit", server_default=text("'submit'")
    )
    client_attempt_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    __table_args__ = (
        UniqueConstraint(
            "user_id", "question_id", "client_attempt_id", name="uq_submission_attempt"
        ),
    )


class WrongAnswer(Base, TimestampMixin):
    __tablename__ = "wrong_answers"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    question_id: Mapped[str] = mapped_column(
        ForeignKey("questions.id", ondelete="CASCADE"), index=True
    )
    last_answer: Mapped[str] = mapped_column(Text, default="")
    reviewed_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    question_ref: Mapped[Question] = relationship()
    __table_args__ = (UniqueConstraint("user_id", "question_id", name="uq_wrong_user_question"),)


class ReviewRecord(Base, TimestampMixin):
    """Immutable history for a wrong-answer review attempt."""

    __tablename__ = "review_records"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    question_id: Mapped[str] = mapped_column(
        ForeignKey("questions.id", ondelete="CASCADE"), index=True
    )
    wrong_answer_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    client_attempt_id: Mapped[str] = mapped_column(String(100))
    correct: Mapped[bool] = mapped_column(Boolean)
    used_hint: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (
        UniqueConstraint("user_id", "client_attempt_id", name="uq_review_user_attempt"),
    )


class StudyPlan(Base, TimestampMixin):
    __tablename__ = "study_plans"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    stages: Mapped[list[dict]] = mapped_column(JSON, default=list)
    source_job_id: Mapped[str | None] = mapped_column(
        ForeignKey("algorithm_jobs.id", ondelete="SET NULL"), nullable=True, unique=True
    )
    course: Mapped[Course] = relationship(back_populates="plans")


class IdempotencyRecord(Base, TimestampMixin):
    """Persist the first result of a client write request.

    The unique key is scoped per user and operation.  Storing the response lets
    a retry return exactly the first successful business result without
    repeating side effects.
    """

    __tablename__ = "idempotency_records"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    scope: Mapped[str] = mapped_column(String(160))
    key: Mapped[str] = mapped_column(String(100))
    request_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20), default="processing")
    response_payload: Mapped[dict | list | None] = mapped_column(JSON, nullable=True)
    user: Mapped[User] = relationship(back_populates="idempotency_records")
    __table_args__ = (
        UniqueConstraint("user_id", "scope", "key", name="uq_idempotency_user_scope_key"),
    )


class AlgorithmJob(Base, TimestampMixin):
    __tablename__ = "algorithm_jobs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    kind: Mapped[str] = mapped_column(String(40), index=True)
    course_id: Mapped[str | None] = mapped_column(
        ForeignKey("courses.id", ondelete="CASCADE"), nullable=True
    )
    question_id: Mapped[str | None] = mapped_column(
        ForeignKey("questions.id", ondelete="CASCADE"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(20), default="pending")
    stage: Mapped[str] = mapped_column(String(40), default="queued")
    progress: Mapped[int] = mapped_column(Integer, default=0)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    schema_version: Mapped[str] = mapped_column(String(20), default="1.0")
    input_payload: Mapped[dict] = mapped_column(JSON, default=dict)
    output_payload: Mapped[dict | list | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    active_dedup_key: Mapped[str | None] = mapped_column(
        String(200), nullable=True, unique=True, index=True
    )
    available_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    worker_id: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WorkerHeartbeat(Base):
    __tablename__ = "worker_heartbeats"
    worker_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    status: Mapped[str] = mapped_column(String(20), default="running")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)


class SourceChunk(Base, TimestampMixin):
    """A versioned source fragment returned by the document-splitting algorithm."""

    __tablename__ = "source_chunks"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    job_id: Mapped[str | None] = mapped_column(
        ForeignKey("algorithm_jobs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    material_id: Mapped[str] = mapped_column(
        ForeignKey("materials.id", ondelete="CASCADE"), index=True
    )
    external_key: Mapped[str] = mapped_column(String(150))
    position: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    page_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    heading_path: Mapped[list[str]] = mapped_column(JSON, default=list)
    char_count: Mapped[int] = mapped_column(Integer)
    token_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    language: Mapped[str] = mapped_column(String(20), default="zh-CN")
    extra_metadata: Mapped[dict] = mapped_column("metadata", JSON, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    material: Mapped[Material] = relationship(back_populates="chunks")
    knowledge_point_links: Mapped[list[KnowledgePointChunk]] = relationship(
        back_populates="chunk", cascade="all, delete-orphan"
    )
    __table_args__ = (UniqueConstraint("job_id", "external_key", name="uq_chunk_job_external_key"),)


class KnowledgePointChunk(Base):
    __tablename__ = "knowledge_point_chunks"
    knowledge_point_id: Mapped[str] = mapped_column(
        ForeignKey("knowledge_points.id", ondelete="CASCADE"), primary_key=True
    )
    chunk_id: Mapped[str] = mapped_column(
        ForeignKey("source_chunks.id", ondelete="CASCADE"), primary_key=True
    )
    relevance: Mapped[float] = mapped_column(Float, default=1.0)
    knowledge_point: Mapped[KnowledgePoint] = relationship(back_populates="chunk_links")
    chunk: Mapped[SourceChunk] = relationship(back_populates="knowledge_point_links")


class KnowledgePointRelation(Base, TimestampMixin):
    __tablename__ = "knowledge_point_relations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    source_id: Mapped[str] = mapped_column(
        ForeignKey("knowledge_points.id", ondelete="CASCADE"), index=True
    )
    target_id: Mapped[str] = mapped_column(
        ForeignKey("knowledge_points.id", ondelete="CASCADE"), index=True
    )
    type: Mapped[str] = mapped_column(String(40))
    weight: Mapped[float] = mapped_column(Float, default=1.0)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_job_id: Mapped[str | None] = mapped_column(
        ForeignKey("algorithm_jobs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    source: Mapped[KnowledgePoint] = relationship(
        foreign_keys=[source_id], back_populates="outgoing_relations"
    )
    target: Mapped[KnowledgePoint] = relationship(foreign_keys=[target_id])
    __table_args__ = (UniqueConstraint("source_id", "target_id", "type", name="uq_point_relation"),)


class QuestionKnowledgePoint(Base):
    __tablename__ = "question_knowledge_points"
    question_id: Mapped[str] = mapped_column(
        ForeignKey("questions.id", ondelete="CASCADE"), primary_key=True
    )
    knowledge_point_id: Mapped[str] = mapped_column(
        ForeignKey("knowledge_points.id", ondelete="CASCADE"), primary_key=True
    )
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    weight: Mapped[float] = mapped_column(Float, default=1.0)
    question: Mapped[Question] = relationship(back_populates="knowledge_point_links")
    knowledge_point: Mapped[KnowledgePoint] = relationship()


class QuestionSourceChunk(Base):
    __tablename__ = "question_source_chunks"
    question_id: Mapped[str] = mapped_column(
        ForeignKey("questions.id", ondelete="CASCADE"), primary_key=True
    )
    chunk_id: Mapped[str] = mapped_column(
        ForeignKey("source_chunks.id", ondelete="CASCADE"), primary_key=True
    )
    question: Mapped[Question] = relationship(back_populates="source_chunk_links")
    chunk: Mapped[SourceChunk] = relationship()
