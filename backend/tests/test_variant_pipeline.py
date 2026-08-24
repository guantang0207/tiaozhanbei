from __future__ import annotations

from copy import deepcopy
from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime, timedelta
import json

import pytest
from pydantic import BaseModel
from sqlalchemy import func, select

from app.algorithms import pipeline, provider, registry
from app.algorithms.contracts import (
    QuestionOutput,
    VariantGenerationContext,
    VariantGenerationResult,
    VariantMetadata,
)
from app.algorithms.defaults import EvidenceVariantGenerator
from app.algorithms.pipeline import JobInputError, build_variant_input, run_one_variant_job
from app.core.database import SessionLocal
from app.core.config import Settings
from app.infrastructure.algorithms.diagnosis_variant_adapter import DiagnosisVariantAdapter
from app.models import (
    AlgorithmJob,
    Course,
    KnowledgePoint,
    KnowledgePointChunk,
    Material,
    Question,
    QuestionKnowledgePoint,
    QuestionSourceChunk,
    SourceChunk,
    Submission,
    Task,
    User,
)
from diagnosis_variant.errors import (
    ProviderContentRejected,
    ProviderNotConfigured,
    ProviderOutputInvalid,
    ProviderQuotaExceeded,
    ProviderRateLimited,
    ProviderRequestFailed,
    ProviderTimeout,
)
from diagnosis_variant.generator.dashscope import DashScopeStructuredLLM
from diagnosis_variant.schemas import (
    AlgorithmGenerationResult,
    DiagnosisVerdict,
    VariantCandidate,
)


VALID_PAYLOAD = {
    "sourceSubmissionId": "submission-frozen",
    "count": 3,
    "constraints": {
        "sameKnowledgePoints": True,
        "difficultyDelta": 1,
        "avoidDuplicateStem": True,
    },
    "algorithmVersion": "diagnosis-dashscope-v1",
}


def _register_test_variant_generator(
    monkeypatch: pytest.MonkeyPatch,
    implementation: object,
    *,
    provider_name: str = "fake",
    model: str = "fake",
) -> None:
    monkeypatch.setattr(registry, "variant_generator", registry.variant_generator)
    monkeypatch.setattr(registry, "_variant_registration", registry._variant_registration)
    registry.register_variant_generator(
        implementation,
        provider=provider_name,
        model=model,
        production_ready=False,
    )


def _normalized_time(value):
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _variant_job_state(job: AlgorithmJob) -> dict[str, object]:
    return {
        "id": job.id,
        "kind": job.kind,
        "course_id": job.course_id,
        "question_id": job.question_id,
        "status": job.status,
        "stage": job.stage,
        "progress": job.progress,
        "attempt_count": job.attempt_count,
        "max_attempts": job.max_attempts,
        "schema_version": job.schema_version,
        "error": job.error,
        "error_code": job.error_code,
        "active_dedup_key": job.active_dedup_key,
        "available_at": _normalized_time(job.available_at),
        "lease_expires_at": _normalized_time(job.lease_expires_at),
        "heartbeat_at": _normalized_time(job.heartbeat_at),
        "worker_id": job.worker_id,
        "started_at": _normalized_time(job.started_at),
        "finished_at": _normalized_time(job.finished_at),
        "created_at": _normalized_time(job.created_at),
        "updated_at": _normalized_time(job.updated_at),
        "input_payload": deepcopy(job.input_payload),
        "output_payload": deepcopy(job.output_payload),
    }


def _reclaim_variant_job_as_new_worker(monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    with SessionLocal() as other_db:
        expired = other_db.get(AlgorithmJob, "variant-job")
        expired.lease_expires_at = pipeline.utc_now() - timedelta(seconds=1)
        other_db.commit()
        monkeypatch.setattr(pipeline, "WORKER_INSTANCE_ID", "worker-new")
        reclaimed = pipeline.claim_next_variant_job(other_db)
        assert reclaimed is not None
        assert reclaimed.id == "variant-job"
        assert reclaimed.worker_id == "worker-new"
        reclaimed.stage = "new-worker-running"
        reclaimed.progress = 37
        reclaimed.error = "new-worker-state"
        reclaimed.error_code = 7999
        reclaimed.heartbeat_at = pipeline.utc_now()
        reclaimed.lease_expires_at = pipeline.utc_now() + timedelta(minutes=5)
        reclaimed.output_payload = {"owner": "worker-new"}
        other_db.commit()
        other_db.refresh(reclaimed)
        return _variant_job_state(reclaimed)


def _seed_variant_graph(db, *, question_type: str = "choice") -> dict[str, object]:
    owner = User(id="user-owner", name="Owner")
    course = Course(id="course-main", user_id=owner.id, name="数据结构", goal="掌握树")
    material = Material(
        id="material-main",
        course_id=course.id,
        original_name="tree.pdf",
        content_type="application/pdf",
        size_bytes=100,
        storage_path="tree.pdf",
        checksum_sha256="a" * 64,
        processing_status="processed",
        slot=0,
    )
    task = Task(id="task-main", course_id=course.id, chapter="树", position=0)
    if question_type == "multiple_choice":
        options = [
            {"key": "A", "text": "根", "correct": True},
            {"key": "B", "text": "内部", "correct": True},
            {"key": "C", "text": "叶", "correct": False},
        ]
        standard_answer = json.dumps(["A", "B"], ensure_ascii=False)
        learner_answer = json.dumps(["B", "C"], ensure_ascii=False)
    else:
        options = [
            {"key": "A", "text": "根", "correct": True},
            {"key": "B", "text": "叶", "correct": False},
        ]
        standard_answer = "A"
        learner_answer = "B"
    question = Question(
        id="question-root",
        course_id=course.id,
        task_id=task.id,
        type=question_type,
        question="前序遍历先访问什么？",
        options=options,
        answer=standard_answer,
        hint="回忆顺序。",
        explanation="前序遍历先访问根。",
        difficulty=2,
        estimated_seconds=60,
    )
    point = KnowledgePoint(
        id="point-tree",
        course_id=course.id,
        name="树的遍历",
        description="前序、中序、后序遍历具有不同顺序。",
        algorithm_key="kp-tree",
        level=1,
        importance=0.9,
        difficulty=2,
        tags=["tree"],
        is_active=True,
    )
    chunk = SourceChunk(
        id="chunk-row-tree",
        job_id="extract-job-main",
        course_id=course.id,
        material_id=material.id,
        external_key="chunk-tree",
        position=4,
        content="前序遍历按照根、左、右的顺序访问结点。",
        page_start=3,
        page_end=4,
        heading_path=["树", "遍历"],
        char_count=20,
        token_count=12,
        content_hash="hash-tree",
        language="zh-CN",
        extra_metadata={"section": "2.1"},
        is_active=True,
    )
    unrelated_material = Material(
        id="material-unrelated",
        course_id=course.id,
        original_name="graph.pdf",
        content_type="application/pdf",
        size_bytes=100,
        storage_path="graph.pdf",
        checksum_sha256="b" * 64,
        processing_status="processed",
        slot=1,
    )
    unrelated_point = KnowledgePoint(
        id="point-unrelated",
        course_id=course.id,
        name="图的遍历",
        description="图使用 BFS 或 DFS。",
        algorithm_key="kp-graph",
        is_active=True,
    )
    unrelated_chunk = SourceChunk(
        id="chunk-row-unrelated",
        job_id="extract-job-main",
        course_id=course.id,
        material_id=unrelated_material.id,
        external_key="chunk-graph",
        position=0,
        content="广度优先遍历使用队列。",
        char_count=11,
        is_active=True,
    )
    submitted_at = datetime(2026, 8, 21, 9, 30, tzinfo=UTC)
    submission = Submission(
        id="submission-frozen",
        user_id=owner.id,
        course_id=course.id,
        task_id=task.id,
        question_id=question.id,
        answer=learner_answer,
        correct=False,
        action="submit",
        used_hint=True,
        created_at=submitted_at,
        updated_at=submitted_at,
    )
    job = AlgorithmJob(
        id="variant-job",
        kind="variant_generation",
        course_id=course.id,
        question_id=question.id,
        status="pending",
        stage="queued",
        progress=0,
        input_payload=dict(VALID_PAYLOAD),
        active_dedup_key="variant_generation:question:question-root:submission:submission-frozen",
        available_at=submitted_at,
    )
    db.add_all(
        [
            owner,
            course,
            material,
            unrelated_material,
            task,
            question,
            point,
            unrelated_point,
            chunk,
            unrelated_chunk,
            submission,
            job,
        ]
    )
    db.flush()
    db.add_all(
        [
            QuestionKnowledgePoint(
                question_id=question.id,
                knowledge_point_id=point.id,
                is_primary=True,
                weight=1.0,
            ),
            QuestionSourceChunk(question_id=question.id, chunk_id=chunk.id),
            KnowledgePointChunk(
                knowledge_point_id=point.id,
                chunk_id=chunk.id,
                relevance=0.83,
            ),
            KnowledgePointChunk(
                knowledge_point_id=unrelated_point.id,
                chunk_id=unrelated_chunk.id,
                relevance=1.0,
            ),
        ]
    )
    db.commit()
    return {
        "owner": owner,
        "course": course,
        "question": question,
        "point": point,
        "chunk": chunk,
        "submission": submission,
        "job": job,
    }


def test_build_variant_input_constructs_complete_frozen_traceable_context_only() -> None:
    with SessionLocal() as db:
        seeded = _seed_variant_graph(db)
        job = db.get(AlgorithmJob, seeded["job"].id)

        context, count, constraints = build_variant_input(db, job)

        assert isinstance(context, VariantGenerationContext)
        assert count == 3
        assert constraints.model_dump() == {
            "same_knowledge_points": True,
            "difficulty_delta": 1,
            "avoid_duplicate_stem": True,
        }
        assert context.course.model_dump() == {
            "id": "course-main",
            "name": "数据结构",
            "goal": "掌握树",
            "knowledge_points": [
                {
                    "key": "kp-tree",
                    "name": "树的遍历",
                    "summary": "前序、中序、后序遍历具有不同顺序。",
                    "parent_key": None,
                    "level": 1,
                    "importance": 0.9,
                    "difficulty": 2,
                    "tags": ["tree"],
                    "chunk_refs": [{"chunk_key": "chunk-tree", "relevance": 0.83}],
                }
            ],
            "chunks": [
                {
                    "key": "chunk-tree",
                    "material_id": "material-main",
                    "order": 4,
                    "content": "前序遍历按照根、左、右的顺序访问结点。",
                    "locator": {
                        "page_start": 3,
                        "page_end": 4,
                        "heading_path": ["树", "遍历"],
                    },
                    "char_count": 20,
                    "token_count": 12,
                    "content_hash": "hash-tree",
                    "language": "zh-CN",
                    "metadata": {"section": "2.1"},
                }
            ],
        }
        assert context.question.key == "question-root"
        assert context.question.knowledge_point_keys == ["kp-tree"]
        assert context.question.source_chunk_keys == ["chunk-tree"]
        assert context.learner_error.model_dump() == {
            "submission_id": "submission-frozen",
            "answer": "B",
            "used_hint": True,
            "submitted_at": datetime(2026, 8, 21, 9, 30, tzinfo=UTC),
            "solution_steps": [],
        }
        assert "kp-graph" not in context.model_dump_json()
        assert "chunk-graph" not in context.model_dump_json()


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ({**VALID_PAYLOAD, "unknown": 1}, "不支持的字段"),
        ({**VALID_PAYLOAD, "sourceSubmissionId": ""}, "sourceSubmissionId"),
        ({**VALID_PAYLOAD, "sourceSubmissionId": 7}, "sourceSubmissionId"),
        ({**VALID_PAYLOAD, "count": True}, "count"),
        ({**VALID_PAYLOAD, "count": 0}, "count"),
        ({**VALID_PAYLOAD, "count": 11}, "count"),
        ({**VALID_PAYLOAD, "algorithmVersion": 1}, "algorithmVersion"),
        ({**VALID_PAYLOAD, "algorithmVersion": "future-v2"}, "algorithmVersion"),
        (
            {**VALID_PAYLOAD, "constraints": {**VALID_PAYLOAD["constraints"], "extra": 1}},
            "constraints",
        ),
        (
            {
                **VALID_PAYLOAD,
                "constraints": {
                    "sameKnowledgePoints": True,
                    "difficultyDelta": 1,
                },
            },
            "constraints",
        ),
        (
            {
                **VALID_PAYLOAD,
                "constraints": {
                    **VALID_PAYLOAD["constraints"],
                    "sameKnowledgePoints": 1,
                },
            },
            "constraints",
        ),
    ],
)
def test_build_variant_input_rejects_noncanonical_payload(payload: dict, message: str) -> None:
    with SessionLocal() as db:
        seeded = _seed_variant_graph(db)
        job = db.get(AlgorithmJob, seeded["job"].id)
        job.input_payload = payload
        db.commit()

        with pytest.raises(JobInputError, match=message):
            build_variant_input(db, job)


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        ("job_course", "课程"),
        ("job_question", "原题"),
        ("course_owner", "用户"),
        ("submission_user", "用户"),
        ("submission_course", "课程"),
        ("submission_question", "原题"),
        ("submission_correct", "错误作答"),
        ("submission_action", "submit"),
        ("question_parent", "变式题"),
        ("question_explanation", "解析"),
        ("point_inactive", "知识点"),
        ("point_course", "知识点"),
        ("chunk_inactive", "资料"),
        ("chunk_course", "资料"),
        ("no_points", "知识点"),
        ("no_chunks", "资料"),
        ("no_traceable_intersection", "追溯"),
    ],
)
def test_build_variant_input_rejects_mismatched_or_untraceable_frozen_records(
    mutation: str, message: str
) -> None:
    with SessionLocal() as db:
        seeded = _seed_variant_graph(db)
        job = db.get(AlgorithmJob, seeded["job"].id)
        question = db.get(Question, seeded["question"].id)
        point = db.get(KnowledgePoint, seeded["point"].id)
        chunk = db.get(SourceChunk, seeded["chunk"].id)
        submission = db.get(Submission, seeded["submission"].id)
        if mutation in {"job_course", "course_owner", "submission_course", "point_course", "chunk_course"}:
            other_user = User(id="user-other", name="Other")
            other_course = Course(
                id="course-other", user_id=other_user.id, name="算法", goal="掌握排序"
            )
            db.add_all([other_user, other_course])
            db.flush()
        if mutation in {"job_question", "submission_question"}:
            other_question = Question(
                id="question-other",
                course_id=question.course_id,
                type="fill",
                question="另一题",
                options=None,
                answer="答案",
                explanation="解析",
            )
            db.add(other_question)
            db.flush()

        if mutation == "job_course":
            job.course_id = "course-other"
        elif mutation == "job_question":
            job.question_id = "question-other"
        elif mutation == "course_owner":
            db.get(Course, "course-main").user_id = "user-other"
        elif mutation == "submission_user":
            other = User(id="user-other-only", name="Other")
            db.add(other)
            db.flush()
            submission.user_id = other.id
        elif mutation == "submission_course":
            submission.course_id = "course-other"
        elif mutation == "submission_question":
            submission.question_id = "question-other"
        elif mutation == "submission_correct":
            submission.correct = True
        elif mutation == "submission_action":
            submission.action = "view_answer"
        elif mutation == "question_parent":
            parent = Question(
                id="question-parent",
                course_id=question.course_id,
                type="fill",
                question="父题",
                options=None,
                answer="答案",
                explanation="解析",
            )
            db.add(parent)
            db.flush()
            question.parent_question_id = parent.id
        elif mutation == "question_explanation":
            question.explanation = "   "
        elif mutation == "point_inactive":
            point.is_active = False
        elif mutation == "point_course":
            point.course_id = "course-other"
        elif mutation == "chunk_inactive":
            chunk.is_active = False
        elif mutation == "chunk_course":
            chunk.course_id = "course-other"
        elif mutation == "no_points":
            db.query(QuestionKnowledgePoint).delete()
        elif mutation == "no_chunks":
            db.query(QuestionSourceChunk).delete()
        elif mutation == "no_traceable_intersection":
            db.query(KnowledgePointChunk).filter(
                KnowledgePointChunk.knowledge_point_id == point.id
            ).delete()
        db.commit()

        with pytest.raises(JobInputError, match=message):
            build_variant_input(db, job)


@pytest.mark.parametrize("target", ["question", "submission"])
@pytest.mark.parametrize(
    "encoded",
    ["not-json", '"A"', "[]", '["A", "A"]', '["A", 2]', '["A", ""]'],
)
def test_build_variant_input_rejects_invalid_multiple_choice_text_encoding(
    target: str, encoded: str
) -> None:
    with SessionLocal() as db:
        seeded = _seed_variant_graph(db, question_type="multiple_choice")
        row = db.get(
            Question if target == "question" else Submission,
            seeded[target].id,
        )
        row.answer = encoded
        db.commit()

        with pytest.raises(JobInputError, match="多选"):
            build_variant_input(db, db.get(AlgorithmJob, seeded["job"].id))


def test_build_variant_input_decodes_multiple_choice_answers_as_unique_string_lists() -> None:
    with SessionLocal() as db:
        seeded = _seed_variant_graph(db, question_type="multiple_choice")

        context, _count, _constraints = build_variant_input(
            db, db.get(AlgorithmJob, seeded["job"].id)
        )

        assert context.question.answer == ["A", "B"]
        assert context.learner_error.answer == ["B", "C"]


def _variant_result(context: VariantGenerationContext) -> VariantGenerationResult:
    question = context.question
    return VariantGenerationResult(
        original_question_id=question.key,
        variants=[
            QuestionOutput(
                key="variant-generated-1",
                type=question.type,
                question="变式：前序遍历先访问什么？",
                options=question.options,
                answer=question.answer,
                hint=question.hint,
                explanation=question.explanation,
                knowledge_point_keys=question.knowledge_point_keys,
                source_chunk_keys=question.source_chunk_keys,
                difficulty=question.difficulty,
                parent_question_id=question.key,
                variant_strategy="change_context",
            )
        ],
        metadata=VariantMetadata(
            requested_count=3,
            generated_count=1,
            algorithm_version="diagnosis-dashscope-v1",
            provider="fake",
            model="fake",
            subject_family="general",
            diagnosis_type="insufficient_evidence",
            source_submission_id=context.learner_error.submission_id,
            validation_summary={
                "accepted_count": 1,
                "rejected_count": 2,
                "generation_rounds": 1,
            },
        ),
    )


@pytest.mark.parametrize(
    ("error", "code", "retryable"),
    [
        (ProviderNotConfigured("missing"), 7001, False),
        (ProviderRequestFailed("upstream"), 7002, True),
        (ProviderTimeout("timeout"), 7003, True),
        (ProviderRateLimited("limited"), 7004, True),
        (ProviderQuotaExceeded("quota"), 7005, False),
        (ProviderContentRejected("sensitive upstream rejection"), 7006, False),
        (ProviderOutputInvalid("invalid"), 7007, False),
    ],
)
def test_variant_package_failures_map_by_exception_type(
    error: Exception, code: int, retryable: bool
) -> None:
    actual_code, message, actual_retryable = pipeline._failure_details(
        "variant_generation", error
    )

    assert (actual_code, actual_retryable) == (code, retryable)
    if isinstance(error, ProviderContentRejected):
        assert "sensitive upstream rejection" not in message


def test_variant_failure_mapping_never_guesses_from_upstream_text() -> None:
    code, _message, retryable = pipeline._failure_details(
        "variant_generation",
        RuntimeError("quota exceeded; content rejected; rate limited; timeout"),
    )

    assert (code, retryable) == (7002, True)


@pytest.mark.parametrize("retry_after", [None, -1, True, 1.5, "4"])
def test_rate_limit_invalid_retry_after_uses_existing_jitter_backoff(
    monkeypatch: pytest.MonkeyPatch, retry_after: object
) -> None:
    fixed_now = datetime(2026, 8, 22, 12, 0, tzinfo=UTC)

    class LimitedGenerator:
        def generate(self, **_kwargs):
            raise ProviderRateLimited("upstream detail", retry_after_seconds=retry_after)

    with SessionLocal() as db:
        _seed_variant_graph(db)
        _register_test_variant_generator(monkeypatch, LimitedGenerator())
        monkeypatch.setattr(pipeline, "utc_now", lambda: fixed_now)
        monkeypatch.setattr(pipeline, "_retry_delay", lambda _attempt: 29)
        monkeypatch.setattr(pipeline, "job_lease_heartbeat", lambda *args: nullcontext())

        returned = run_one_variant_job(db)

        assert returned is not None
        assert returned.status == "pending"
        assert returned.error_code == 7004
        assert _normalized_time(returned.available_at) == fixed_now + timedelta(seconds=29)


@pytest.mark.parametrize("retry_after", [0, 17, 86_400])
def test_rate_limit_exact_nonnegative_integer_retry_after_uses_failure_now(
    monkeypatch: pytest.MonkeyPatch, retry_after: int
) -> None:
    fixed_now = datetime(2026, 8, 22, 12, 0, tzinfo=UTC)

    class LimitedGenerator:
        def generate(self, **_kwargs):
            raise ProviderRateLimited("upstream detail", retry_after_seconds=retry_after)

    with SessionLocal() as db:
        _seed_variant_graph(db)
        _register_test_variant_generator(monkeypatch, LimitedGenerator())
        monkeypatch.setattr(pipeline, "utc_now", lambda: fixed_now)
        monkeypatch.setattr(
            pipeline,
            "_retry_delay",
            lambda _attempt: (_ for _ in ()).throw(AssertionError("jitter must not run")),
        )
        monkeypatch.setattr(pipeline, "job_lease_heartbeat", lambda *args: nullcontext())

        returned = run_one_variant_job(db)

        assert returned is not None
        assert returned.status == "pending"
        assert returned.error_code == 7004
        assert _normalized_time(returned.available_at) == fixed_now + timedelta(
            seconds=retry_after
        )


@pytest.mark.parametrize(
    ("fixed_now", "retry_after"),
    [
        (datetime(2026, 8, 22, 12, 0, tzinfo=UTC), 10**100),
        (datetime(9999, 12, 30, 12, 0, tzinfo=UTC), 172_800),
    ],
)
def test_rate_limit_overflow_falls_back_without_leaving_owned_running_job(
    monkeypatch: pytest.MonkeyPatch,
    fixed_now: datetime,
    retry_after: int,
) -> None:
    class LimitedGenerator:
        def generate(self, **_kwargs):
            raise ProviderRateLimited("upstream detail", retry_after_seconds=retry_after)

    with SessionLocal() as db:
        _seed_variant_graph(db)
        _register_test_variant_generator(monkeypatch, LimitedGenerator())
        monkeypatch.setattr(pipeline, "utc_now", lambda: fixed_now)
        monkeypatch.setattr(pipeline, "_retry_delay", lambda _attempt: 29)
        monkeypatch.setattr(pipeline, "job_lease_heartbeat", lambda *args: nullcontext())

        returned = run_one_variant_job(db)

        assert returned is not None
        assert returned.status == "pending"
        assert returned.stage == "retry_wait"
        assert returned.error_code == 7004
        assert returned.worker_id is None
        assert returned.lease_expires_at is None
        assert returned.heartbeat_at is None
        assert _normalized_time(returned.available_at) == fixed_now + timedelta(seconds=29)


@pytest.mark.parametrize(
    "retry_at",
    [datetime(2030, 1, 1), True, "2030-01-01T00:00:00Z", object()],
)
def test_rate_limit_invalid_absolute_deadline_uses_existing_jitter_backoff(
    monkeypatch: pytest.MonkeyPatch, retry_at: object
) -> None:
    fixed_now = datetime(2026, 8, 22, 12, 0, tzinfo=UTC)

    class LimitedGenerator:
        def generate(self, **_kwargs):
            raise ProviderRateLimited("upstream detail", retry_at=retry_at)

    with SessionLocal() as db:
        _seed_variant_graph(db)
        _register_test_variant_generator(monkeypatch, LimitedGenerator())
        monkeypatch.setattr(pipeline, "utc_now", lambda: fixed_now)
        monkeypatch.setattr(pipeline, "_retry_delay", lambda _attempt: 29)
        monkeypatch.setattr(pipeline, "job_lease_heartbeat", lambda *args: nullcontext())

        returned = run_one_variant_job(db)

        assert returned is not None
        assert returned.error_code == 7004
        assert _normalized_time(returned.available_at) == fixed_now + timedelta(seconds=29)


def test_rate_limit_past_absolute_deadline_is_clamped_to_failure_now(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixed_now = datetime(2030, 1, 1, 12, 0, tzinfo=UTC)

    class LimitedGenerator:
        def generate(self, **_kwargs):
            raise ProviderRateLimited(
                "upstream detail", retry_at=fixed_now - timedelta(seconds=30)
            )

    with SessionLocal() as db:
        _seed_variant_graph(db)
        _register_test_variant_generator(monkeypatch, LimitedGenerator())
        monkeypatch.setattr(pipeline, "utc_now", lambda: fixed_now)
        monkeypatch.setattr(pipeline, "job_lease_heartbeat", lambda *args: nullcontext())

        returned = run_one_variant_job(db)

        assert returned is not None
        assert returned.error_code == 7004
        assert _normalized_time(returned.available_at) == fixed_now


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (ProviderQuotaExceeded("private quota response"), 7005),
        (ProviderContentRejected("private rejection text"), 7006),
        (ProviderOutputInvalid("private malformed output"), 7007),
    ],
)
def test_nonretryable_variant_provider_failures_terminate_on_first_attempt(
    monkeypatch: pytest.MonkeyPatch, error: Exception, code: int
) -> None:
    class FailingGenerator:
        def generate(self, **_kwargs):
            raise error

    with SessionLocal() as db:
        _seed_variant_graph(db)
        _register_test_variant_generator(monkeypatch, FailingGenerator())
        monkeypatch.setattr(pipeline, "job_lease_heartbeat", lambda *args: nullcontext())

        returned = run_one_variant_job(db)

        assert returned is not None
        assert returned.attempt_count == 1
        assert returned.status == "failed"
        assert returned.stage == "failed"
        assert returned.error_code == code
        assert returned.available_at is None
        assert "private" not in returned.error


@pytest.mark.parametrize(
    ("failure_kind", "expected_code", "expected_error_type"),
    [
        ("request", 7002, "ProviderRequestFailed"),
        ("provider_output", 7007, "ProviderOutputInvalid"),
        ("validation", 7007, "ValidationError"),
    ],
)
def test_variant_failure_logs_only_safe_classification_without_raw_exception_content(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failure_kind: str,
    expected_code: int,
    expected_error_type: str,
) -> None:
    sentinels = (
        "API_KEY=sk-review2-secret",
        "learner answer=B-review2-secret",
        "FULL_SOURCE=review2-private-chunk",
    )
    raw_detail = " | ".join(sentinels)

    class StrictPayload(BaseModel):
        count: int

    class FailingGenerator:
        def generate(self, **_kwargs):
            if failure_kind == "request":
                raise ProviderRequestFailed(raw_detail)
            if failure_kind == "provider_output":
                raise ProviderOutputInvalid(raw_detail)
            StrictPayload.model_validate({"count": raw_detail})
            raise AssertionError("validation must fail")

    with SessionLocal() as db:
        _seed_variant_graph(db)
        _register_test_variant_generator(monkeypatch, FailingGenerator())
        monkeypatch.setattr(pipeline, "job_lease_heartbeat", lambda *args: nullcontext())
        caplog.set_level("ERROR", logger="app.algorithms.pipeline")
        caplog.clear()

        returned = run_one_variant_job(db)

        assert returned is not None
        assert returned.error_code == expected_code
        assert returned.output_payload is None
        public_state = json.dumps(
            {
                "error": returned.error,
                "output": returned.output_payload,
            },
            ensure_ascii=False,
        )
        for sentinel in sentinels:
            assert sentinel not in caplog.text
            assert sentinel not in public_state
        assert "Traceback" not in caplog.text
        assert f"businessCode={expected_code}" in caplog.text
        assert f"errorType={expected_error_type}" in caplog.text


def test_zero_variant_result_is_output_invalid_on_first_attempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class EmptyGenerator:
        def generate(self, *, context, **_kwargs):
            return VariantGenerationResult(
                original_question_id=context.question.key,
                variants=[],
                metadata=VariantMetadata(
                    requested_count=3,
                    generated_count=0,
                    algorithm_version="diagnosis-dashscope-v1",
                    provider="diagnosis_dashscope",
                    model="qwen-plus",
                    subject_family="general",
                    diagnosis_type="insufficient_evidence",
                    source_submission_id=context.learner_error.submission_id,
                ),
            )

    with SessionLocal() as db:
        _seed_variant_graph(db)
        _register_test_variant_generator(
            monkeypatch,
            EmptyGenerator(),
            provider_name="diagnosis_dashscope",
            model="qwen-plus",
        )
        monkeypatch.setattr(pipeline, "job_lease_heartbeat", lambda *args: nullcontext())

        returned = run_one_variant_job(db)

        assert returned is not None
        assert returned.attempt_count == 1
        assert returned.status == "failed"
        assert returned.error_code == 7007


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("requested_count", 2),
        ("algorithm_version", "unexpected-v2"),
        ("source_submission_id", "submission-other"),
    ],
)
def test_result_metadata_must_match_frozen_job_payload_before_any_insert(
    monkeypatch: pytest.MonkeyPatch, field: str, value: object
) -> None:
    class MismatchedGenerator:
        def generate(self, *, context, **_kwargs):
            result = _variant_result(context)
            return result.model_copy(
                update={"metadata": result.metadata.model_copy(update={field: value})}
            )

    with SessionLocal() as db:
        _seed_variant_graph(db)
        _register_test_variant_generator(monkeypatch, MismatchedGenerator())
        monkeypatch.setattr(pipeline, "job_lease_heartbeat", lambda *args: nullcontext())

        returned = run_one_variant_job(db)

        assert returned is not None
        assert returned.status == "failed"
        assert returned.error_code == 7007
        assert db.scalar(
            select(func.count(Question.id)).where(
                Question.parent_question_id == "question-root"
            )
        ) == 0


def test_completed_variant_job_persists_only_fixed_safe_audit_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sentinel = "PROMPT learner=B FULL_SOURCE private rejection text"

    class AuditedGenerator:
        def generate(self, *, context, **_kwargs):
            result = _variant_result(context)
            return result.model_copy(
                update={
                    "warnings": [sentinel],
                    "metadata": result.metadata.model_copy(
                        update={
                            "provider": "diagnosis_dashscope",
                            "model": "qwen-plus",
                            "subject_family": "science",
                            "diagnosis_type": "reasoning_error",
                            "validation_summary": {
                                "requested_count": 3,
                                "accepted_count": 1,
                                "rejected_count": 2,
                                "generation_rounds": 2,
                                "boolean_is_not_integer": True,
                                "text": sentinel,
                                "nested": {"answer": sentinel},
                                sentinel: 99,
                            },
                        }
                    ),
                }
            )

    with SessionLocal() as db:
        _seed_variant_graph(db)
        _register_test_variant_generator(
            monkeypatch,
            AuditedGenerator(),
            provider_name="diagnosis_dashscope",
            model="qwen-plus",
        )
        monkeypatch.setattr(pipeline, "job_lease_heartbeat", lambda *args: nullcontext())

        returned = run_one_variant_job(db)

        assert returned is not None
        assert returned.status == "completed"
        output = dict(returned.output_payload)
        variant_ids = output.pop("variantIds")
        assert len(variant_ids) == 1
        assert isinstance(variant_ids[0], str) and variant_ids[0]
        assert output == {
            "schemaVersion": "1.0",
            "originalQuestionId": "question-root",
            "requestedCount": 3,
            "generatedCount": 1,
            "algorithmVersion": "diagnosis-dashscope-v1",
            "provider": "diagnosis_dashscope",
            "model": "qwen-plus",
            "subjectFamily": "science",
            "diagnosisType": "reasoning_error",
            "sourceSubmissionId": "submission-frozen",
            "validationSummary": {
                "requestedCount": 3,
                "acceptedCount": 1,
                "rejectedCount": 2,
                "generationRounds": 2,
            },
            "warnings": ["仅生成 1/3 道通过校验的变式题"],
        }
        serialized = json.dumps(returned.output_payload, ensure_ascii=False)
        assert sentinel not in serialized
        assert "前序遍历按照根、左、右的顺序访问结点。" not in serialized
        assert '"answer"' not in serialized
        assert "nested" not in serialized


def test_real_diagnosis_adapter_result_completes_worker_and_inserts_variant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class StructuredService:
        def generate(self, problem, count, constraints, on_progress=None):
            del constraints
            if on_progress is not None:
                on_progress("validating", 70)
            return AlgorithmGenerationResult(
                candidates=[
                    VariantCandidate(
                        candidate_id="candidate-real-adapter",
                        question_type="choice",
                        problem_text="后序遍历最后访问什么？",
                        options=[
                            {"key": "A", "text": "根", "correct": True},
                            {"key": "B", "text": "叶", "correct": False},
                        ],
                        standard_answer="A",
                        standard_solution="后序遍历最后访问根。",
                        hint="回忆后序遍历。",
                        knowledge_point_keys=["kp-tree"],
                        source_chunk_keys=["chunk-tree"],
                        difficulty=2,
                        variant_strategy="change_context",
                        subject_family="programming",
                        diagnosis_summary="训练遍历顺序",
                        generation_config={"round": 1},
                    )
                ],
                diagnosis=DiagnosisVerdict(
                    problem_id=problem.problem_id,
                    subject_family="programming",
                    error_type="concept_misunderstanding",
                    error_description="混淆遍历顺序",
                    target_knowledge_point_keys=["kp-tree"],
                    confidence=0.9,
                    evidence_sufficient=True,
                ),
                validation_summary={
                    "requested_count": count,
                    "accepted_count": 1,
                    "rejected_count": count - 1,
                    "generation_rounds": 1,
                },
            )

    adapter = DiagnosisVariantAdapter(
        StructuredService(), provider="diagnosis_dashscope", model="qwen-plus"
    )
    configured = Settings(
        _env_file=None,
        app_env="development",
        variant_algorithm_provider="diagnosis_dashscope",
        dashscope_api_key="test-key",
    )
    monkeypatch.setattr(provider, "get_settings", lambda: configured)
    monkeypatch.setattr(provider, "build_diagnosis_variant_adapter", lambda _settings: adapter)
    monkeypatch.setattr(pipeline, "job_lease_heartbeat", lambda *args: nullcontext())
    monkeypatch.setattr(registry, "variant_generator", registry.variant_generator)
    monkeypatch.setattr(registry, "_variant_registration", registry._variant_registration)

    with SessionLocal() as db:
        _seed_variant_graph(db)
        provider.configure_algorithms()

        returned = run_one_variant_job(db)

        assert returned is not None
        assert returned.status == "completed"
        assert returned.error_code is None
        assert returned.output_payload["algorithmVersion"] == "diagnosis-dashscope-v1"
        assert db.scalar(
            select(func.count(Question.id)).where(
                Question.parent_question_id == "question-root"
            )
        ) == 1


def test_explicit_evidence_provider_configures_and_completes_worker_with_inserts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configured = Settings(
        _env_file=None,
        app_env="test",
        variant_algorithm_provider="evidence_test",
        dashscope_api_key=None,
    )
    monkeypatch.setattr(provider, "get_settings", lambda: configured)
    monkeypatch.setattr(pipeline, "job_lease_heartbeat", lambda *args: nullcontext())
    monkeypatch.setattr(registry, "variant_generator", registry.variant_generator)
    monkeypatch.setattr(registry, "_variant_registration", registry._variant_registration)

    with SessionLocal() as db:
        _seed_variant_graph(db)
        provider.configure_algorithms()

        identity = registry.variant_registration_identity()
        assert isinstance(registry.variant_generator, EvidenceVariantGenerator)
        assert identity is not None
        assert (identity.provider, identity.model, identity.production_ready) == (
            "evidence_test",
            "deterministic",
            False,
        )

        returned = run_one_variant_job(db)

        assert returned is not None
        assert returned.status == "completed"
        assert returned.error_code is None
        assert returned.output_payload["algorithmVersion"] == "diagnosis-dashscope-v1"
        assert returned.output_payload["provider"] == "evidence_test"
        assert returned.output_payload["model"] == "deterministic"
        assert returned.output_payload["diagnosisType"] == "insufficient_evidence"
        assert returned.output_payload["validationSummary"] == {
            "requestedCount": 3,
            "acceptedCount": 3,
            "rejectedCount": 0,
            "generationRounds": 1,
        }
        assert db.scalar(
            select(func.count(Question.id)).where(
                Question.parent_question_id == "question-root"
            )
        ) == 3


@pytest.mark.parametrize(
    ("field", "sentinel"),
    [
        ("provider", "PROMPT learner answer provider"),
        ("model", "FULL_SOURCE model secret"),
        ("subject_family", "private subject content"),
        ("diagnosis_type", "upstream rejection diagnosis"),
    ],
)
def test_untrusted_audit_identity_scalar_fails_before_insert_without_persisting_secret(
    monkeypatch: pytest.MonkeyPatch, field: str, sentinel: str
) -> None:
    class SentinelGenerator:
        def generate(self, *, context, **_kwargs):
            result = _variant_result(context)
            return result.model_copy(
                update={"metadata": result.metadata.model_copy(update={field: sentinel})}
            )

    with SessionLocal() as db:
        _seed_variant_graph(db)
        _register_test_variant_generator(monkeypatch, SentinelGenerator())
        monkeypatch.setattr(pipeline, "job_lease_heartbeat", lambda *args: nullcontext())

        returned = run_one_variant_job(db)

        assert returned is not None
        assert returned.status == "failed"
        assert returned.error_code == 7007
        assert returned.output_payload is None
        assert sentinel not in (returned.error or "")
        assert db.scalar(
            select(func.count(Question.id)).where(
                Question.parent_question_id == "question-root"
            )
        ) == 0


@pytest.mark.parametrize(
    "summary",
    [
        {"rejected_count": 2},
        {"generation_rounds": 1},
        {"generation_rounds": True, "rejected_count": 2},
        {"generation_rounds": 0, "rejected_count": 2},
        {"generation_rounds": 3, "rejected_count": 2},
        {"generation_rounds": 1, "rejected_count": True},
        {"generation_rounds": 1, "rejected_count": -1},
        {"generation_rounds": 1, "rejected_count": 3},
        {"generation_rounds": 2, "rejected_count": 6},
    ],
)
def test_impossible_validation_summary_fails_before_insert(
    monkeypatch: pytest.MonkeyPatch, summary: dict[str, object]
) -> None:
    class InvalidSummaryGenerator:
        def generate(self, *, context, **_kwargs):
            result = _variant_result(context)
            return result.model_copy(
                update={
                    "metadata": result.metadata.model_copy(
                        update={"validation_summary": summary}
                    )
                }
            )

    with SessionLocal() as db:
        _seed_variant_graph(db)
        _register_test_variant_generator(monkeypatch, InvalidSummaryGenerator())
        monkeypatch.setattr(pipeline, "job_lease_heartbeat", lambda *args: nullcontext())

        returned = run_one_variant_job(db)

        assert returned is not None
        assert returned.status == "failed"
        assert returned.error_code == 7007
        assert returned.output_payload is None
        assert db.scalar(
            select(func.count(Question.id)).where(
                Question.parent_question_id == "question-root"
            )
        ) == 0


@pytest.mark.parametrize(
    ("rounds", "rejected"),
    [(1, 2), (2, 5)],
)
def test_validation_summary_derives_authoritative_counts_and_accepts_sound_boundary(
    monkeypatch: pytest.MonkeyPatch, rounds: int, rejected: int
) -> None:
    class BoundarySummaryGenerator:
        def generate(self, *, context, **_kwargs):
            result = _variant_result(context)
            return result.model_copy(
                update={
                    "metadata": result.metadata.model_copy(
                        update={
                            "validation_summary": {
                                "requested_count": 999,
                                "accepted_count": 888,
                                "rejected_count": rejected,
                                "generation_rounds": rounds,
                            }
                        }
                    )
                }
            )

    with SessionLocal() as db:
        _seed_variant_graph(db)
        _register_test_variant_generator(monkeypatch, BoundarySummaryGenerator())
        monkeypatch.setattr(pipeline, "job_lease_heartbeat", lambda *args: nullcontext())

        returned = run_one_variant_job(db)

        assert returned is not None
        assert returned.status == "completed"
        assert returned.output_payload["validationSummary"] == {
            "requestedCount": 3,
            "acceptedCount": 1,
            "rejectedCount": rejected,
            "generationRounds": rounds,
        }


def test_http_date_retry_after_keeps_absolute_deadline_across_provider_worker_delay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider_now = datetime(2030, 1, 1, 12, 0, tzinfo=UTC)
    retry_deadline = provider_now + timedelta(seconds=10)
    failure_now = provider_now + timedelta(seconds=5)

    class ResultSchema(BaseModel):
        answer: str

    class RateLimitError(Exception):
        __module__ = "openai"
        status_code = 429
        response = {
            "headers": {
                "retry-after": retry_deadline.strftime("%a, %d %b %Y %H:%M:%S GMT")
            }
        }

    class Completions:
        def create(self, **_kwargs):
            raise RateLimitError("limited")

    completions = Completions()
    client = type(
        "Client",
        (),
        {"chat": type("Chat", (), {"completions": completions})()},
    )()
    llm = DashScopeStructuredLLM(api_key="test-key", client=client)

    class ProviderGenerator:
        def generate(self, **_kwargs):
            llm.structured_call(
                system_prompt="system",
                user_message="user",
                output_schema=ResultSchema,
            )

    from diagnosis_variant.generator import dashscope

    with SessionLocal() as db:
        _seed_variant_graph(db)
        _register_test_variant_generator(monkeypatch, ProviderGenerator())
        monkeypatch.setattr(dashscope, "_utc_now", lambda: provider_now)
        monkeypatch.setattr(pipeline, "utc_now", lambda: failure_now)
        monkeypatch.setattr(pipeline, "job_lease_heartbeat", lambda *args: nullcontext())

        returned = run_one_variant_job(db)

        assert returned is not None
        assert returned.status == "pending"
        assert returned.error_code == 7004
        assert _normalized_time(returned.available_at) == retry_deadline


class RecordingProgressGenerator:
    def __init__(self, db) -> None:
        self.db = db
        self.context: VariantGenerationContext | None = None
        self.count: int | None = None
        self.constraints = None
        self.snapshots: list[tuple[str, int]] = []

    def generate(self, *, context, count, constraints, progress):
        self.context = context
        self.count = count
        self.constraints = constraints
        for stage, percentage in [
            ("diagnosing", 20),
            ("generating", 50),
            ("validating", 70),
            ("completed", 100),
        ]:
            progress(stage, percentage)
            owned = self.db.get(AlgorithmJob, "variant-job")
            self.db.refresh(owned)
            self.snapshots.append((owned.stage, owned.progress))
        return _variant_result(context)


def test_worker_passes_full_frozen_context_progress_and_persists_only_after_85(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with SessionLocal() as db:
        seeded = _seed_variant_graph(db)
        newer = Submission(
            id="submission-newer",
            user_id=seeded["owner"].id,
            course_id=seeded["course"].id,
            task_id=seeded["question"].task_id,
            question_id=seeded["question"].id,
            answer="A",
            correct=False,
            action="submit",
            created_at=datetime(2026, 8, 21, 10, 0, tzinfo=UTC),
        )
        db.add(newer)
        db.commit()
        generator = RecordingProgressGenerator(db)
        _register_test_variant_generator(monkeypatch, generator)
        heartbeat_active = False

        @contextmanager
        def tracking_heartbeat(*args):
            nonlocal heartbeat_active
            del args
            heartbeat_active = True
            try:
                yield
            finally:
                heartbeat_active = False

        monkeypatch.setattr(pipeline, "job_lease_heartbeat", tracking_heartbeat)
        real_persist = pipeline.persist_variant_result
        before_persist: list[tuple[str, int]] = []

        def checking_persist(db, *, job_id, worker_id, result):
            assert heartbeat_active is True
            persisted = db.get(AlgorithmJob, job_id)
            db.refresh(persisted)
            before_persist.append((persisted.stage, persisted.progress))
            return real_persist(
                db,
                job_id=job_id,
                worker_id=worker_id,
                result=result,
            )

        monkeypatch.setattr(pipeline, "persist_variant_result", checking_persist)

        completed = run_one_variant_job(db)

        assert completed is not None
        assert completed.status == "completed"
        assert completed.progress == 100
        assert generator.context is not None
        assert generator.context.learner_error.submission_id == "submission-frozen"
        assert generator.context.learner_error.answer == "B"
        assert generator.context.course.knowledge_points[0].chunk_refs[0].relevance == 0.83
        assert generator.count == 3
        assert generator.constraints.difficulty_delta == 1
        assert generator.snapshots == [
            ("diagnosing", 20),
            ("generating", 50),
            ("validating", 70),
            ("validating", 70),
        ]
        assert before_persist == [("persisting", 85)]
        assert heartbeat_active is False


@pytest.mark.parametrize(
    ("stage", "percentage"),
    [("generating", 50), ("completed", 100), ("unknown", 20)],
)
def test_worker_rejects_progress_after_lease_expiry_even_when_completed_is_ignored(
    monkeypatch: pytest.MonkeyPatch, stage: str, percentage: int
) -> None:
    class ExpiringGenerator:
        def generate(self, *, context, count, constraints, progress):
            del count, constraints
            with SessionLocal() as other_db:
                owned = other_db.get(AlgorithmJob, "variant-job")
                owned.lease_expires_at = pipeline.utc_now() - timedelta(seconds=1)
                other_db.commit()
            progress(stage, percentage)
            return _variant_result(context)

    with SessionLocal() as db:
        _seed_variant_graph(db)
        _register_test_variant_generator(monkeypatch, ExpiringGenerator())
        monkeypatch.setattr(pipeline, "job_lease_heartbeat", lambda *args: nullcontext())

        returned = run_one_variant_job(db)

        assert returned is not None
        assert returned.status == "running"
        assert returned.progress == 5
        assert returned.worker_id is not None
        assert db.scalar(
            select(func.count(Question.id)).where(
                Question.parent_question_id == "question-root"
            )
        ) == 0


def test_worker_inserts_nothing_when_second_worker_reclaims_after_persisting_85(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class CompletingGenerator:
        def generate(self, *, context, count, constraints, progress):
            del count, constraints
            progress("validating", 70)
            return _variant_result(context)

    with SessionLocal() as db:
        _seed_variant_graph(db)
        _register_test_variant_generator(monkeypatch, CompletingGenerator())
        monkeypatch.setattr(pipeline, "job_lease_heartbeat", lambda *args: nullcontext())
        real_persist = pipeline.persist_variant_result

        def reclaim_then_persist(db, *, job_id, worker_id, result):
            with SessionLocal() as other_db:
                reclaimed = other_db.get(AlgorithmJob, job_id)
                assert reclaimed.stage == "persisting"
                assert reclaimed.progress == 85
                reclaimed.lease_expires_at = pipeline.utc_now() - timedelta(seconds=1)
                other_db.commit()
                monkeypatch.setattr(pipeline, "WORKER_INSTANCE_ID", "second-worker")
                claimed = pipeline.claim_next_variant_job(other_db)
                assert claimed is not None
                assert claimed.id == job_id
                assert claimed.worker_id == "second-worker"
            return real_persist(
                db,
                job_id=job_id,
                worker_id=worker_id,
                result=result,
            )

        monkeypatch.setattr(pipeline, "persist_variant_result", reclaim_then_persist)

        returned = run_one_variant_job(db)

        assert returned is not None
        assert returned.status == "running"
        assert returned.worker_id == "second-worker"
        assert returned.progress == 5
        assert returned.output_payload is None
        assert db.scalar(
            select(func.count(Question.id)).where(
                Question.parent_question_id == "question-root"
            )
        ) == 0


def test_stale_provider_failure_cannot_overwrite_reclaimed_worker_job(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    expected_state: dict[str, object] = {}

    class ReclaimedThenFailingGenerator:
        def generate(self, *, context, count, constraints, progress):
            del context, count, constraints, progress
            expected_state.update(_reclaim_variant_job_as_new_worker(monkeypatch))
            raise RuntimeError("old worker provider failed")

    with SessionLocal() as db:
        _seed_variant_graph(db)
        _register_test_variant_generator(
            monkeypatch, ReclaimedThenFailingGenerator()
        )
        monkeypatch.setattr(pipeline, "job_lease_heartbeat", lambda *args: nullcontext())

        returned = run_one_variant_job(db)

        assert returned is not None
        db.refresh(returned)
        assert _variant_job_state(returned) == expected_state
        assert db.scalar(
            select(func.count(Question.id)).where(
                Question.parent_question_id == "question-root"
            )
        ) == 0


def test_stale_reporter_failure_cannot_overwrite_reclaim_after_initial_fence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    expected_state: dict[str, object] = {}

    class InvalidReporterGenerator:
        def generate(self, *, context, count, constraints, progress):
            del context, count, constraints
            progress("invalid-stage", 20)
            raise AssertionError("invalid progress must stop the generator")

    with SessionLocal() as db:
        _seed_variant_graph(db)
        _register_test_variant_generator(monkeypatch, InvalidReporterGenerator())
        monkeypatch.setattr(pipeline, "job_lease_heartbeat", lambda *args: nullcontext())
        real_assert_owned = pipeline._assert_owned_job_lease

        def assert_then_reclaim(db, *, job_id, worker_id):
            real_assert_owned(db, job_id=job_id, worker_id=worker_id)
            expected_state.update(_reclaim_variant_job_as_new_worker(monkeypatch))

        monkeypatch.setattr(pipeline, "_assert_owned_job_lease", assert_then_reclaim)

        returned = run_one_variant_job(db)

        assert returned is not None
        db.refresh(returned)
        assert _variant_job_state(returned) == expected_state
        assert db.scalar(
            select(func.count(Question.id)).where(
                Question.parent_question_id == "question-root"
            )
        ) == 0


class LeaseStealingGenerator:
    def generate(self, *, context, count, constraints, progress):
        del count, constraints
        progress("diagnosing", 20)
        with SessionLocal() as other_db:
            owned = other_db.get(AlgorithmJob, "variant-job")
            owned.worker_id = "another-worker"
            other_db.commit()
        progress("generating", 50)
        return _variant_result(context)


def test_worker_discards_generator_result_immediately_after_lease_loss(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with SessionLocal() as db:
        _seed_variant_graph(db)
        _register_test_variant_generator(monkeypatch, LeaseStealingGenerator())
        monkeypatch.setattr(pipeline, "job_lease_heartbeat", lambda *args: nullcontext())

        returned = run_one_variant_job(db)

        assert returned is not None
        assert returned.status == "running"
        assert returned.worker_id == "another-worker"
        assert db.scalar(
            select(func.count(Question.id)).where(Question.parent_question_id == "question-root")
        ) == 0


@pytest.mark.parametrize(
    "events",
    [
        [("diagnosing", 20), ("generating", 19)],
        [("unknown", 20)],
        [("diagnosing", True)],
        [("diagnosing", 85)],
        [("completed", 100.0)],
    ],
)
def test_worker_rejects_invalid_or_regressing_algorithm_progress(
    monkeypatch: pytest.MonkeyPatch, events: list[tuple[str, object]]
) -> None:
    class InvalidProgressGenerator:
        def generate(self, *, context, count, constraints, progress):
            del count, constraints
            for event in events:
                progress(*event)
            return _variant_result(context)

    with SessionLocal() as db:
        _seed_variant_graph(db)
        _register_test_variant_generator(monkeypatch, InvalidProgressGenerator())
        monkeypatch.setattr(pipeline, "job_lease_heartbeat", lambda *args: nullcontext())

        failed = run_one_variant_job(db)

        assert failed is not None
        assert failed.status == "failed"
        assert failed.stage == "failed"
        assert db.scalar(
            select(func.count(Question.id)).where(Question.parent_question_id == "question-root")
        ) == 0
