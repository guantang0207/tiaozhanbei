from __future__ import annotations

from datetime import date

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.algorithms.pipeline import enqueue_follow_up_if_needed, lock_task_for_follow_up
from app.domain.practice.entities import QuestionKind, QuestionOption
from app.models import Course, KnowledgePoint, Question, Submission, Task, WrongAnswer
from app.ports.repositories import QuestionState, SubmissionDraft, SubmissionResult


class SqlAlchemyPracticeRepository:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._locked_tasks: dict[str, Task] = {}

    def lock_task(self, user_id: str, task_id: str) -> bool:
        task = self._session.scalar(
            select(Task)
            .join(Course, Course.id == Task.course_id)
            .where(
                Task.id == task_id,
                Task.status != "archived",
                Course.user_id == user_id,
            )
        )
        if task is None:
            return False
        locked_task = lock_task_for_follow_up(self._session, task)
        if locked_task is None:
            return False
        self._locked_tasks[task_id] = locked_task
        return True

    def get_question_for_user(self, user_id: str, question_id: str) -> QuestionState | None:
        row = self._session.execute(
            select(Question, Task)
            .join(Course, Course.id == Question.course_id)
            .outerjoin(Task, Task.id == Question.task_id)
            .where(Question.id == question_id, Course.user_id == user_id)
        ).one_or_none()
        if row is None:
            return None
        question, task = row
        options = tuple(
            QuestionOption(
                key=str(option["key"]),
                text=str(option["text"]),
                is_correct=bool(option.get("correct", False)),
            )
            for option in (question.options or [])
        )
        return QuestionState(
            id=question.id,
            course_id=question.course_id,
            task_id=question.task_id or "",
            parent_question_id=question.parent_question_id,
            kind=QuestionKind(question.type),
            answer=question.answer,
            options=options,
            hint=question.hint,
            explanation=question.explanation,
            knowledge_points=tuple(question.knowledge_points or []),
            active=task is not None and task.status != "archived",
        )

    def get_submission_by_key(
        self, user_id: str, question_id: str, client_attempt_id: str
    ) -> SubmissionResult | None:
        submission = self._session.scalar(
            select(Submission).where(
                Submission.user_id == user_id,
                Submission.question_id == question_id,
                Submission.client_attempt_id == client_attempt_id,
            )
        )
        return None if submission is None else self._to_submission_result(submission)

    def has_progress_submission(
        self, user_id: str, task_id: str, root_question_id: str
    ) -> bool:
        submission_id = self._session.scalar(
            select(Submission.id)
            .join(Question, Question.id == Submission.question_id)
            .where(
                Submission.user_id == user_id,
                Submission.task_id == task_id,
                Submission.counts_for_progress.is_(True),
                or_(
                    Question.id == root_question_id,
                    Question.parent_question_id == root_question_id,
                ),
            )
            .limit(1)
        )
        return submission_id is not None

    def save_submission(self, draft: SubmissionDraft) -> SubmissionResult:
        submission = Submission(
            user_id=draft.user_id,
            course_id=draft.course_id,
            task_id=draft.task_id,
            question_id=draft.question_id,
            answer=draft.answer,
            correct=draft.correct,
            counts_for_progress=draft.counts_for_progress,
            action=draft.action,
            used_hint=draft.used_hint,
            client_attempt_id=draft.client_attempt_id,
        )
        self._session.add(submission)
        self._session.flush()
        return self._to_submission_result(submission)

    def get_proficiency(self, course_id: str, point_name: str) -> int:
        value = self._session.scalar(
            select(KnowledgePoint.proficiency).where(
                KnowledgePoint.course_id == course_id,
                KnowledgePoint.name == point_name,
            )
        )
        return 0 if value is None else value

    def set_proficiency(self, course_id: str, point_name: str, value: int) -> None:
        point = self._session.scalar(
            select(KnowledgePoint).where(
                KnowledgePoint.course_id == course_id,
                KnowledgePoint.name == point_name,
            )
        )
        if point is None:
            point = KnowledgePoint(course_id=course_id, name=point_name, proficiency=value)
            self._session.add(point)
        else:
            point.proficiency = value

    def update_wrong_answer(
        self,
        *,
        user_id: str,
        course_id: str,
        question_id: str,
        answer: str,
        correct: bool,
    ) -> None:
        wrong_answer = self._session.scalar(
            select(WrongAnswer).where(
                WrongAnswer.user_id == user_id,
                WrongAnswer.question_id == question_id,
            )
        )
        if correct:
            if wrong_answer is not None:
                wrong_answer.reviewed_on = date.today()
            return
        if wrong_answer is None:
            self._session.add(
                WrongAnswer(
                    user_id=user_id,
                    course_id=course_id,
                    question_id=question_id,
                    last_answer=answer,
                )
            )
            return
        wrong_answer.last_answer = answer
        wrong_answer.reviewed_on = None

    def schedule_follow_up(self, user_id: str, task_id: str) -> bool:
        locked_task = self._locked_tasks.get(task_id)
        if locked_task is None:
            return False
        self._session.flush()
        return (
            enqueue_follow_up_if_needed(
                self._session,
                locked_task,
                user_id,
                task_locked=True,
            )
            is not None
        )

    @staticmethod
    def _to_submission_result(submission: Submission) -> SubmissionResult:
        return SubmissionResult(
            submission_id=submission.id,
            correct=submission.correct,
            counts_for_progress=submission.counts_for_progress,
            action=submission.action,
            used_hint=submission.used_hint,
        )


class SqlAlchemyUnitOfWork:
    def __init__(self, session: Session) -> None:
        self._session = session
        self.practice = SqlAlchemyPracticeRepository(session)

    def __enter__(self) -> SqlAlchemyUnitOfWork:
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        if exc_type is not None:
            self.rollback()

    def commit(self) -> None:
        self._session.commit()

    def rollback(self) -> None:
        self._session.rollback()
