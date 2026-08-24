from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from app.domain.practice.entities import QuestionKind, QuestionOption


@dataclass(frozen=True, slots=True)
class QuestionState:
    id: str
    course_id: str
    task_id: str
    parent_question_id: str | None
    kind: QuestionKind
    answer: str
    options: tuple[QuestionOption, ...]
    hint: str
    explanation: str
    knowledge_points: tuple[str, ...]
    active: bool

    @property
    def root_question_id(self) -> str:
        return self.parent_question_id or self.id


@dataclass(frozen=True, slots=True)
class SubmissionDraft:
    user_id: str
    course_id: str
    task_id: str
    question_id: str
    answer: str
    correct: bool
    counts_for_progress: bool
    action: str
    used_hint: bool
    client_attempt_id: str


@dataclass(frozen=True, slots=True)
class SubmissionResult:
    submission_id: str
    correct: bool
    counts_for_progress: bool
    action: str
    used_hint: bool


class PracticeRepository(Protocol):
    def lock_task(self, user_id: str, task_id: str) -> bool: ...

    def get_question_for_user(self, user_id: str, question_id: str) -> QuestionState | None: ...

    def get_submission_by_key(
        self, user_id: str, question_id: str, client_attempt_id: str
    ) -> SubmissionResult | None: ...

    def has_progress_submission(
        self, user_id: str, task_id: str, root_question_id: str
    ) -> bool: ...

    def save_submission(self, draft: SubmissionDraft) -> SubmissionResult: ...

    def get_proficiency(self, course_id: str, point_name: str) -> int: ...

    def set_proficiency(self, course_id: str, point_name: str, value: int) -> None: ...

    def update_wrong_answer(
        self,
        *,
        user_id: str,
        course_id: str,
        question_id: str,
        answer: str,
        correct: bool,
    ) -> None: ...

    def schedule_follow_up(self, user_id: str, task_id: str) -> bool: ...


class UnitOfWork(Protocol):
    practice: PracticeRepository

    def __enter__(self) -> UnitOfWork: ...

    def __exit__(self, exc_type, exc, traceback) -> None: ...

    def commit(self) -> None: ...

    def rollback(self) -> None: ...
