from __future__ import annotations

from typing import Protocol


class ReviewRepository(Protocol):
    def list_wrong_answers(
        self, *, course_id: str | None, page: int, page_size: int
    ) -> dict: ...

    def wrong_answer_detail(self, wrong_id: str) -> dict: ...

    def redo_wrong_answer(
        self,
        *,
        wrong_id: str,
        answer: str | None,
        action: str,
        used_hint: bool,
        client_attempt_id: str | None,
        request_value: dict,
    ) -> dict: ...

    def hint(self, wrong_id: str) -> dict: ...

    def solution(self, wrong_id: str) -> dict: ...

    def delete(self, wrong_id: str) -> dict: ...

    def mark_reviewed(self, wrong_id: str) -> dict: ...
