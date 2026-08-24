from __future__ import annotations

from dataclasses import dataclass

from app.ports.review import ReviewRepository


@dataclass(frozen=True, slots=True)
class RedoWrongAnswerCommand:
    wrong_id: str
    answer: str | None
    action: str
    used_hint: bool
    client_attempt_id: str | None
    request_value: dict


class ReviewApplicationService:
    def __init__(self, repository: ReviewRepository) -> None:
        self._repository = repository

    def list_wrong_answers(
        self, *, course_id: str | None, page: int, page_size: int
    ) -> dict:
        return self._repository.list_wrong_answers(
            course_id=course_id,
            page=page,
            page_size=page_size,
        )

    def detail(self, wrong_id: str) -> dict:
        return self._repository.wrong_answer_detail(wrong_id)

    def redo(self, command: RedoWrongAnswerCommand) -> dict:
        return self._repository.redo_wrong_answer(
            wrong_id=command.wrong_id,
            answer=command.answer,
            action=command.action,
            used_hint=command.used_hint,
            client_attempt_id=command.client_attempt_id,
            request_value=command.request_value,
        )

    def hint(self, wrong_id: str) -> dict:
        return self._repository.hint(wrong_id)

    def solution(self, wrong_id: str) -> dict:
        return self._repository.solution(wrong_id)

    def delete(self, wrong_id: str) -> dict:
        return self._repository.delete(wrong_id)

    def mark_reviewed(self, wrong_id: str) -> dict:
        return self._repository.mark_reviewed(wrong_id)
