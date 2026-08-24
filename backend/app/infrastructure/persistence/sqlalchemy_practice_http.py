from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import current_user_id
from app.core.http import ApiError
from app.core.idempotency import (
    IdempotencyReservation,
    complete_idempotency,
    reserve_idempotency,
)
from app.models import Course, Question, Submission, Task, WrongAnswer
from app.ports.practice_http import IdempotencyState
from app.services import serialize_question, serialize_task


class SqlAlchemyPracticeRouteContext:
    def __init__(self, session: Session) -> None:
        self._session = session

    def require_course(self, course_id: str) -> None:
        exists = self._session.scalar(
            select(Course.id).where(
                Course.id == course_id,
                Course.user_id == current_user_id(self._session),
            )
        )
        if exists is None:
            raise ApiError(status_code=404, code=3001, message="课程不存在")

    def require_active_task(self, course_id: str, task_id: str) -> None:
        exists = self._session.scalar(
            select(Task.id)
            .join(Course, Course.id == Task.course_id)
            .where(
                Task.id == task_id,
                Task.course_id == course_id,
                Task.status != "archived",
                Course.user_id == current_user_id(self._session),
            )
        )
        if exists is None:
            raise ApiError(status_code=404, code=5002, message="活动练习任务不存在")

    def list_tasks(self, course_id: str) -> list[dict]:
        self.require_course(course_id)
        tasks = self._session.scalars(
            select(Task)
            .where(Task.course_id == course_id, Task.status != "archived")
            .order_by(Task.position, Task.created_at, Task.id)
        ).all()
        return [serialize_task(self._session, task) for task in tasks]

    def list_task_questions(self, course_id: str, task_id: str) -> list[dict]:
        self.require_course(course_id)
        self.require_active_task(course_id, task_id)
        questions = self._session.scalars(
            select(Question)
            .where(
                Question.course_id == course_id,
                Question.task_id == task_id,
                Question.parent_question_id.is_(None),
            )
            .order_by(Question.position, Question.created_at, Question.id)
        ).all()
        completed_question_ids = set(
            self._session.scalars(
                select(Submission.question_id).where(
                    Submission.user_id == current_user_id(self._session),
                    Submission.course_id == course_id,
                    Submission.task_id == task_id,
                    Submission.counts_for_progress.is_(True),
                    Submission.question_id.in_([question.id for question in questions]),
                )
            ).all()
        )
        return [
            serialize_question(question, completed=question.id in completed_question_ids)
            for question in questions
        ]

    def list_course_questions(self, course_id: str) -> list[dict]:
        self.require_course(course_id)
        questions = self._session.scalars(
            select(Question)
            .join(Task, Task.id == Question.task_id)
            .where(
                Question.course_id == course_id,
                Question.parent_question_id.is_(None),
                Task.status != "archived",
            )
        ).all()
        return [serialize_question(question) for question in questions]

    def resolve_hint_question_id(
        self, course_id: str, task_id: str, question_id: str | None
    ) -> str | None:
        query = select(Question.id).where(
            Question.course_id == course_id,
            Question.task_id == task_id,
        )
        if question_id is not None:
            query = query.where(Question.id == question_id)
        return self._session.scalar(
            query.order_by(Question.position, Question.created_at, Question.id).limit(1)
        )

    def current_user_id(self) -> str:
        return current_user_id(self._session)

    def wrong_answer_exists(self, question_id: str) -> bool:
        return (
            self._session.scalar(
                select(WrongAnswer.id).where(
                    WrongAnswer.user_id == current_user_id(self._session),
                    WrongAnswer.question_id == question_id,
                )
            )
            is not None
        )

    def reserve_idempotency(
        self, *, scope: str, key: str | None, request_value: dict
    ) -> IdempotencyState:
        reservation = reserve_idempotency(
            self._session,
            scope=scope,
            key=key,
            request_value=request_value,
        )
        replay_payload = (
            reservation.replay_payload
            if isinstance(reservation.replay_payload, dict)
            else None
        )
        return IdempotencyState(reservation, replay_payload, reservation.is_replay)

    def complete_idempotency(self, state: IdempotencyState, response: dict) -> None:
        if not isinstance(state.token, IdempotencyReservation):
            raise TypeError("invalid idempotency reservation")
        complete_idempotency(state.token, response)

    def commit(self) -> None:
        self._session.commit()
