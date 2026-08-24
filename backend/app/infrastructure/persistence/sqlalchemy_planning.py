from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.auth import current_user_id
from app.core.http import ApiError
from app.models import Course, StudyPlan
from app.services import course_mastery


class SqlAlchemyPlanningRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get_plan(self, course_id: str) -> dict:
        course = self._session.scalar(
            select(Course)
            .options(selectinload(Course.knowledge_points))
            .where(
                Course.id == course_id,
                Course.user_id == current_user_id(self._session),
            )
        )
        if course is None:
            raise ApiError(status_code=404, code=3001, message="课程不存在")
        plan = self._session.scalar(
            select(StudyPlan)
            .where(
                StudyPlan.course_id == course_id,
                StudyPlan.status == "completed",
            )
            .order_by(StudyPlan.version.desc())
        )
        return {
            "courseName": course.name,
            "mastery": course_mastery(self._session, course.id),
            "stages": plan.stages if plan else [],
        }
