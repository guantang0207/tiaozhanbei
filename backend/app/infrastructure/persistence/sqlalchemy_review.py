from __future__ import annotations

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.auth import current_user_id
from app.core.http import ApiError
from app.core.idempotency import complete_idempotency, reserve_idempotency
from app.models import ReviewRecord, WrongAnswer, new_id
from app.services import record_submission, serialize_question


class SqlAlchemyReviewRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    @staticmethod
    def _serialize_wrong(wrong: WrongAnswer, *, detail: bool = False) -> dict:
        question = wrong.question_ref
        result = {
            "id": wrong.id,
            "questionId": question.id,
            "topic": question.question,
            "tag": (question.knowledge_points or ["未分类"])[0],
            "date": wrong.created_at.date().isoformat(),
            "courseId": wrong.course_id,
        }
        if detail:
            result.update(serialize_question(question))
            result["id"] = wrong.id
            result["questionId"] = question.id
        return result

    def _get_wrong(self, wrong_id: str) -> WrongAnswer:
        wrong = self._session.scalar(
            select(WrongAnswer)
            .options(selectinload(WrongAnswer.question_ref))
            .where(
                WrongAnswer.id == wrong_id,
                WrongAnswer.user_id == current_user_id(self._session),
            )
        )
        if wrong is None:
            raise ApiError(status_code=404, code=6001, message="错题不存在")
        return wrong

    def list_wrong_answers(
        self, *, course_id: str | None, page: int, page_size: int
    ) -> dict:
        user_id = current_user_id(self._session)
        filters = [WrongAnswer.user_id == user_id]
        if course_id:
            filters.append(WrongAnswer.course_id == course_id)
        total = self._session.scalar(
            select(func.count(WrongAnswer.id)).where(*filters)
        ) or 0
        reviewed_count = self._session.scalar(
            select(func.count(WrongAnswer.id)).where(
                *filters,
                WrongAnswer.reviewed_on == date.today(),
            )
        ) or 0
        rows = self._session.scalars(
            select(WrongAnswer)
            .options(selectinload(WrongAnswer.question_ref))
            .where(*filters)
            .order_by(WrongAnswer.updated_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        return {
            "items": [self._serialize_wrong(row) for row in rows],
            "page": page,
            "pageSize": page_size,
            "total": total,
            "reviewedCount": reviewed_count,
        }

    def wrong_answer_detail(self, wrong_id: str) -> dict:
        return self._serialize_wrong(self._get_wrong(wrong_id), detail=True)

    def redo_wrong_answer(
        self,
        *,
        wrong_id: str,
        answer: str | None,
        action: str,
        used_hint: bool,
        client_attempt_id: str | None,
        request_value: dict,
    ) -> dict:
        reservation = reserve_idempotency(
            self._session,
            scope=f"wrong:{wrong_id}:redo",
            key=client_attempt_id,
            request_value=request_value,
        )
        if reservation.is_replay:
            assert isinstance(reservation.replay_payload, dict)
            return reservation.replay_payload
        wrong = self._get_wrong(wrong_id)
        if action == "submit" and not answer:
            raise ApiError(status_code=400, code=5004, message="请先提交答案")
        submitted_answer = answer or ""
        attempt_id = client_attempt_id or f"review-{new_id()}"
        question = wrong.question_ref
        user_id = current_user_id(self._session)
        correct, _ = record_submission(
            self._session,
            user_id=user_id,
            course_id=wrong.course_id,
            task_id=question.task_id,
            question=question,
            answer=submitted_answer,
            client_attempt_id=attempt_id,
            force_incorrect=action == "view_answer",
            counts_for_progress=False,
            action=action,
            used_hint=used_hint,
        )
        self._session.add(
            ReviewRecord(
                user_id=user_id,
                course_id=wrong.course_id,
                question_id=question.id,
                wrong_answer_id=wrong.id,
                client_attempt_id=attempt_id,
                correct=correct,
                used_hint=used_hint,
            )
        )
        if correct:
            self._session.delete(wrong)
        result = {
            "correct": correct,
            "correctAnswer": question.answer,
            "explanation": question.explanation,
            "removedFromWrong": correct,
        }
        complete_idempotency(reservation, result)
        self._session.commit()
        return result

    def hint(self, wrong_id: str) -> dict:
        return {"hint": self.wrong_answer_detail(wrong_id)["hint"]}

    def solution(self, wrong_id: str) -> dict:
        question = self._get_wrong(wrong_id).question_ref
        return {"answer": question.answer, "explanation": question.explanation}

    def delete(self, wrong_id: str) -> dict:
        wrong = self._get_wrong(wrong_id)
        self._session.delete(wrong)
        self._session.commit()
        return {"success": True}

    def mark_reviewed(self, wrong_id: str) -> dict:
        wrong = self._session.scalar(
            select(WrongAnswer).where(
                WrongAnswer.id == wrong_id,
                WrongAnswer.user_id == current_user_id(self._session),
            )
        )
        if wrong is None:
            return {"success": True, "alreadyRemoved": True}
        wrong.reviewed_on = date.today()
        self._session.commit()
        return {"success": True, "reviewedOn": wrong.reviewed_on.isoformat()}
