from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import current_user_id
from app.core.http import ApiError
from app.core.idempotency import complete_idempotency, reserve_idempotency
from app.models import Course, Question, Task
from app.services import record_submission, serialize_question


class SqlAlchemyVariantRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def _get_question(self, question_id: str) -> Question:
        question = self._session.scalar(
            select(Question)
            .join(Course, Course.id == Question.course_id)
            .where(
                Question.id == question_id,
                Course.user_id == current_user_id(self._session),
            )
        )
        if question is None:
            raise ApiError(status_code=404, code=5002, message="题目不存在")
        return question

    def _require_active(self, question: Question) -> None:
        if question.task_id is None:
            raise ApiError(status_code=409, code=5002, message="题目不属于活动练习任务")
        active_task = self._session.scalar(
            select(Task)
            .join(Course, Course.id == Task.course_id)
            .where(
                Task.id == question.task_id,
                Task.course_id == question.course_id,
                Task.status != "archived",
                Course.user_id == current_user_id(self._session),
            )
        )
        if active_task is None:
            raise ApiError(status_code=404, code=5002, message="活动练习任务不存在")

    def list_variants(self, question_id: str) -> list[dict]:
        original = self._get_question(question_id)
        self._require_active(original)
        rows = self._session.scalars(
            select(Question).where(Question.parent_question_id == question_id)
        ).all()
        return [serialize_question(question) for question in rows]

    def submit_variant(
        self,
        *,
        variant_id: str,
        answer: str | None,
        action: str,
        used_hint: bool,
        client_attempt_id: str | None,
        request_value: dict,
    ) -> dict:
        question = self._get_question(variant_id)
        if question.parent_question_id is None:
            raise ApiError(status_code=409, code=5002, message="题目不是变式题")
        self._require_active(question)
        if action == "submit" and not answer:
            raise ApiError(status_code=400, code=5004, message="请先提交答案")
        reservation = reserve_idempotency(
            self._session,
            scope=f"variant:{variant_id}:submit",
            key=client_attempt_id,
            request_value=request_value,
        )
        if reservation.is_replay:
            assert isinstance(reservation.replay_payload, dict)
            return reservation.replay_payload
        correct, added = record_submission(
            self._session,
            user_id=current_user_id(self._session),
            course_id=question.course_id,
            task_id=question.task_id,
            question=question,
            answer=answer or "",
            client_attempt_id=client_attempt_id,
            force_incorrect=action == "view_answer",
            counts_for_progress=False,
            action=action,
            used_hint=used_hint,
        )
        result = {
            "correct": correct,
            "correctAnswer": question.answer,
            "explanation": question.explanation,
            "addedToWrong": added,
        }
        complete_idempotency(reservation, result)
        self._session.commit()
        return result
