from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.auth import current_user_id
from app.core.http import ApiError
from app.core.idempotency import complete_idempotency, reserve_idempotency
from app.models import Course, Submission, User


class SqlAlchemyUserRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def _current_user(self) -> User:
        user = self._session.get(User, current_user_id(self._session))
        assert user is not None
        return user

    def _get_course(self, course_id: str) -> Course:
        course = self._session.scalar(
            select(Course).where(
                Course.id == course_id,
                Course.user_id == current_user_id(self._session),
            )
        )
        if course is None:
            raise ApiError(status_code=404, code=3001, message="课程不存在")
        return course

    def profile(self) -> dict:
        user = self._current_user()
        return {
            "name": user.name,
            "days": user.study_days,
            "totalQuestions": self._session.scalar(
                select(func.count(Submission.id)).where(Submission.user_id == user.id)
            )
            or 0,
            "courses": self._session.scalar(
                select(func.count(Course.id)).where(Course.user_id == user.id)
            )
            or 0,
        }

    def stats(self) -> dict:
        user = self._current_user()
        study_seconds = self._session.scalar(
            select(func.coalesce(func.sum(Course.study_seconds), 0)).where(
                Course.user_id == user.id
            )
        ) or 0
        return {
            "totalTime": f"{study_seconds // 3600}h{(study_seconds % 3600) // 60}min",
            "totalQuestions": self._session.scalar(
                select(func.count(Submission.id)).where(Submission.user_id == user.id)
            )
            or 0,
            "courses": self._session.scalar(
                select(func.count(Course.id)).where(Course.user_id == user.id)
            )
            or 0,
        }

    def report_study_time(
        self,
        *,
        course_id: str,
        seconds: int,
        client_attempt_id: str | None,
        request_value: dict,
    ) -> dict:
        course = self._get_course(course_id)
        reservation = reserve_idempotency(
            self._session,
            scope=f"course:{course.id}:study-time",
            key=client_attempt_id,
            request_value=request_value,
        )
        if reservation.is_replay:
            assert isinstance(reservation.replay_payload, dict)
            return reservation.replay_payload
        course.study_seconds += seconds
        result = {"courseId": course.id, "totalSeconds": course.study_seconds}
        complete_idempotency(reservation, result)
        self._session.commit()
        return result

    def clear_cache(self) -> dict:
        current_user_id(self._session)
        return {
            "success": True,
            "serverStateChanged": False,
            "message": "浏览器缓存仅由当前设备清理，服务端任务和学习记录不会删除",
        }
