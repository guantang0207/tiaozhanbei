from __future__ import annotations

from datetime import UTC, datetime, timedelta
import sys
import types

import pytest
from sqlalchemy import select


# The repository itself is dependency-light, but its shared HTTP/auth error types
# import FastAPI.  The challenge environment intentionally omits FastAPI, so keep
# these narrow import shims local to this test module.
try:  # pragma: no cover - exercised only when the optional dependency is present
    import fastapi  # noqa: F401
except ModuleNotFoundError:  # pragma: no cover - environment-specific setup
    fastapi_module = types.ModuleType("fastapi")

    class HTTPException(Exception):
        def __init__(self, *, status_code: int, detail: str, headers=None) -> None:
            super().__init__(detail)
            self.status_code = status_code
            self.detail = detail
            self.headers = headers

    class _Request:
        method = "GET"
        headers: dict[str, str] = {}
        state = types.SimpleNamespace()

    class _Response:
        def set_cookie(self, *args, **kwargs) -> None:
            pass

        def delete_cookie(self, *args, **kwargs) -> None:
            pass

    fastapi_module.HTTPException = HTTPException
    fastapi_module.Depends = lambda value=None: value
    fastapi_module.Security = lambda value=None: value
    fastapi_module.Request = _Request
    fastapi_module.Response = _Response
    responses_module = types.ModuleType("fastapi.responses")

    class JSONResponse:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def render(self, content):
            return b""

    responses_module.JSONResponse = JSONResponse
    security_module = types.ModuleType("fastapi.security")

    class APIKeyCookie:
        def __init__(self, *args, **kwargs) -> None:
            pass

    security_module.APIKeyCookie = APIKeyCookie
    sys.modules["fastapi"] = fastapi_module
    sys.modules["fastapi.responses"] = responses_module
    sys.modules["fastapi.security"] = security_module

from app.core.database import SessionLocal
from app.core.http import ApiError
from app.infrastructure.persistence.sqlalchemy_jobs import SqlAlchemyJobRepository
from app.models import AlgorithmJob, Course, Question, Submission, Task, User


def _seed_question(db, *, owner_id: str = "user-owner", course_id: str = "course-1"):
    owner = User(id=owner_id, name="Owner")
    course = Course(id=course_id, user_id=owner_id, name="数据结构", goal="掌握树")
    task = Task(id=f"task-{course_id}", course_id=course_id, chapter="树", position=0)
    question = Question(
        id=f"question-{course_id}",
        course_id=course_id,
        task_id=task.id,
        type="choice",
        question="前序遍历先访问什么？",
        options=[
            {"key": "A", "text": "根", "correct": True},
            {"key": "B", "text": "叶", "correct": False},
            {"key": "C", "text": "内部", "correct": False},
        ],
        answer="A",
        explanation="前序遍历先访问根。",
    )
    db.add_all([owner, course, task, question])
    db.flush()
    return owner, course, question


def _submission(
    db,
    *,
    submission_id: str,
    user_id: str,
    course_id: str,
    question_id: str,
    answer: str = "B",
    correct: bool = False,
    action: str = "submit",
    created_at: datetime,
) -> Submission:
    row = Submission(
        id=submission_id,
        user_id=user_id,
        course_id=course_id,
        question_id=question_id,
        answer=answer,
        correct=correct,
        action=action,
        created_at=created_at,
        updated_at=created_at,
    )
    db.add(row)
    db.flush()
    return row


@pytest.mark.parametrize("entry", ["enqueue_variants", "generate_variants"])
def test_variant_entries_freeze_latest_owned_incorrect_submit_and_server_payload(entry: str) -> None:
    with SessionLocal() as db:
        owner, course, question = _seed_question(db)
        other = User(id="user-other", name="Other")
        other_course = Course(
            id="course-other", user_id=other.id, name="算法", goal="掌握排序"
        )
        db.add_all([other, other_course])
        base = datetime(2026, 8, 21, 8, 0, tzinfo=UTC)
        _submission(
            db,
            submission_id="wrong-old",
            user_id=owner.id,
            course_id=course.id,
            question_id=question.id,
            created_at=base,
        )
        _submission(
            db,
            submission_id="correct-newer",
            user_id=owner.id,
            course_id=course.id,
            question_id=question.id,
            answer="A",
            correct=True,
            created_at=base + timedelta(minutes=1),
        )
        _submission(
            db,
            submission_id="preview-newer",
            user_id=owner.id,
            course_id=course.id,
            question_id=question.id,
            action="view_answer",
            created_at=base + timedelta(minutes=2),
        )
        _submission(
            db,
            submission_id="other-user-newer",
            user_id=other.id,
            course_id=course.id,
            question_id=question.id,
            created_at=base + timedelta(minutes=3),
        )
        _submission(
            db,
            submission_id="other-course-newer",
            user_id=owner.id,
            course_id=other_course.id,
            question_id=question.id,
            created_at=base + timedelta(minutes=4),
        )
        latest = _submission(
            db,
            submission_id="wrong-latest",
            user_id=owner.id,
            course_id=course.id,
            question_id=question.id,
            answer="C",
            # Every excluded record above is newer.  The selected row must be
            # the latest record that satisfies every ownership/error/action filter.
            created_at=base + timedelta(seconds=30),
        )
        db.info["current_user_id"] = owner.id
        repository = SqlAlchemyJobRepository(db)

        if entry == "enqueue_variants":
            result = repository.enqueue_variants(
                request={
                    "questionId": question.id,
                    "payload": {
                        "sourceSubmissionId": "attacker-selected",
                        "count": 10,
                        "constraints": {"difficultyDelta": 2},
                        "algorithmVersion": "attacker-version",
                        "unknown": "ignored",
                    },
                },
                idempotency_key="variant-freeze-request-1",
            )
        else:
            result = repository.generate_variants(
                question_id=question.id,
                idempotency_key="variant-freeze-legacy-1",
            )

        job = db.get(AlgorithmJob, result["id"])
        assert job is not None
        assert job.input_payload == {
            "sourceSubmissionId": latest.id,
            "count": 3,
            "constraints": {
                "sameKnowledgePoints": True,
                "difficultyDelta": 1,
                "avoidDuplicateStem": True,
            },
            "algorithmVersion": "diagnosis-dashscope-v1",
        }
        assert job.active_dedup_key.endswith(f":submission:{latest.id}")


@pytest.mark.parametrize("entry", ["enqueue_variants", "generate_variants"])
def test_variant_entries_reject_question_without_owned_incorrect_submit(entry: str) -> None:
    with SessionLocal() as db:
        owner, _course, question = _seed_question(db)
        db.info["current_user_id"] = owner.id
        repository = SqlAlchemyJobRepository(db)

        with pytest.raises(ApiError) as caught:
            if entry == "enqueue_variants":
                repository.enqueue_variants(
                    request={"questionId": question.id, "payload": {}},
                    idempotency_key=None,
                )
            else:
                repository.generate_variants(question_id=question.id, idempotency_key=None)

        assert caught.value.status_code == 404
        assert caught.value.code == 6001


def test_variant_idempotency_replays_same_freeze_and_new_submission_gets_new_job() -> None:
    with SessionLocal() as db:
        owner, course, question = _seed_question(db)
        base = datetime(2026, 8, 21, 8, 0, tzinfo=UTC)
        _submission(
            db,
            submission_id="wrong-first",
            user_id=owner.id,
            course_id=course.id,
            question_id=question.id,
            created_at=base,
        )
        db.info["current_user_id"] = owner.id
        repository = SqlAlchemyJobRepository(db)

        first = repository.generate_variants(
            question_id=question.id,
            idempotency_key="variant-idempotency-first",
        )
        replay = repository.generate_variants(
            question_id=question.id,
            idempotency_key="variant-idempotency-first",
        )
        _submission(
            db,
            submission_id="wrong-second",
            user_id=owner.id,
            course_id=course.id,
            question_id=question.id,
            answer="C",
            created_at=base + timedelta(minutes=1),
        )
        second = repository.generate_variants(
            question_id=question.id,
            idempotency_key="variant-idempotency-second",
        )

        assert replay == first
        assert second["id"] != first["id"]
        jobs = list(
            db.scalars(
                select(AlgorithmJob)
                .where(AlgorithmJob.kind == "variant_generation")
                .order_by(AlgorithmJob.created_at, AlgorithmJob.id)
            ).all()
        )
        assert [job.input_payload["sourceSubmissionId"] for job in jobs] == [
            "wrong-first",
            "wrong-second",
        ]
        assert len({job.active_dedup_key for job in jobs}) == 2
