from __future__ import annotations

from dataclasses import replace

from app.ports.repositories import (
    PracticeRepository,
    QuestionState,
    SubmissionDraft,
    SubmissionResult,
)


class InMemoryPracticeRepository(PracticeRepository):
    def __init__(self, question: QuestionState) -> None:
        self.question = question
        self.submissions: dict[tuple[str, str, str], SubmissionResult] = {}
        self.saved_drafts: list[SubmissionDraft] = []
        self.proficiency = {name: 1 for name in question.knowledge_points}
        self.wrong_question_ids: set[str] = set()
        self.progress_recorded = False
        self.scheduled_follow_ups: list[tuple[str, str]] = []
        self.locked_tasks: list[tuple[str, str]] = []

    def lock_task(self, user_id: str, task_id: str) -> bool:
        self.locked_tasks.append((user_id, task_id))
        return self.question.active and task_id == self.question.task_id

    def get_question_for_user(self, user_id: str, question_id: str) -> QuestionState | None:
        if user_id != "user-1" or question_id != self.question.id:
            return None
        return self.question

    def get_submission_by_key(
        self, user_id: str, question_id: str, client_attempt_id: str
    ) -> SubmissionResult | None:
        return self.submissions.get((user_id, question_id, client_attempt_id))

    def has_progress_submission(
        self, user_id: str, task_id: str, root_question_id: str
    ) -> bool:
        return self.progress_recorded

    def save_submission(self, draft: SubmissionDraft) -> SubmissionResult:
        result = SubmissionResult(
            submission_id=f"submission-{len(self.saved_drafts) + 1}",
            correct=draft.correct,
            counts_for_progress=draft.counts_for_progress,
            action=draft.action,
            used_hint=draft.used_hint,
        )
        self.saved_drafts.append(draft)
        self.submissions[(draft.user_id, draft.question_id, draft.client_attempt_id)] = result
        if draft.counts_for_progress:
            self.progress_recorded = True
        return result

    def get_proficiency(self, course_id: str, point_name: str) -> int:
        return self.proficiency.get(point_name, 0)

    def set_proficiency(self, course_id: str, point_name: str, value: int) -> None:
        self.proficiency[point_name] = value

    def update_wrong_answer(
        self,
        *,
        user_id: str,
        course_id: str,
        question_id: str,
        answer: str,
        correct: bool,
    ) -> None:
        if correct:
            self.wrong_question_ids.discard(question_id)
        else:
            self.wrong_question_ids.add(question_id)

    def seed_submission(
        self, user_id: str, question_id: str, client_attempt_id: str, result: SubmissionResult
    ) -> None:
        self.submissions[(user_id, question_id, client_attempt_id)] = replace(result)

    def schedule_follow_up(self, user_id: str, task_id: str) -> bool:
        self.scheduled_follow_ups.append((user_id, task_id))
        return True


class InMemoryUnitOfWork:
    def __init__(self, repository: InMemoryPracticeRepository) -> None:
        self.practice = repository
        self.commits = 0
        self.rollbacks = 0

    def __enter__(self) -> InMemoryUnitOfWork:
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        if exc_type is not None:
            self.rollback()

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1
