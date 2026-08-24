from fastapi import Depends
from sqlalchemy.orm import Session

from app.application.auth.services import AuthApplicationService
from app.application.courses.services import CourseApplicationService
from app.application.health.services import HealthApplicationService
from app.application.jobs.services import JobApplicationService
from app.application.planning.services import PlanningApplicationService
from app.application.practice.services import PracticeApplicationService
from app.application.review.services import ReviewApplicationService
from app.application.users.services import UserApplicationService
from app.application.variants.services import VariantApplicationService
from app.core.database import get_db
from app.infrastructure.persistence.sqlalchemy_auth import SqlAlchemyAuthRepository
from app.infrastructure.persistence.sqlalchemy_courses import SqlAlchemyCourseRepository
from app.infrastructure.persistence.sqlalchemy_health import SqlAlchemyReadinessProbe
from app.infrastructure.persistence.sqlalchemy_jobs import SqlAlchemyJobRepository
from app.infrastructure.persistence.sqlalchemy_planning import SqlAlchemyPlanningRepository
from app.infrastructure.persistence.sqlalchemy_practice_repository import SqlAlchemyUnitOfWork
from app.infrastructure.persistence.sqlalchemy_practice_http import SqlAlchemyPracticeRouteContext
from app.infrastructure.persistence.sqlalchemy_review import SqlAlchemyReviewRepository
from app.infrastructure.persistence.sqlalchemy_users import SqlAlchemyUserRepository
from app.infrastructure.persistence.sqlalchemy_variants import SqlAlchemyVariantRepository


def get_auth_service(db: Session = Depends(get_db)) -> AuthApplicationService:
    return AuthApplicationService(SqlAlchemyAuthRepository(db))


def get_health_service(db: Session = Depends(get_db)) -> HealthApplicationService:
    return HealthApplicationService(SqlAlchemyReadinessProbe(db))


def get_course_service(db: Session = Depends(get_db)) -> CourseApplicationService:
    return CourseApplicationService(SqlAlchemyCourseRepository(db))


def get_review_service(db: Session = Depends(get_db)) -> ReviewApplicationService:
    return ReviewApplicationService(SqlAlchemyReviewRepository(db))


def get_user_service(db: Session = Depends(get_db)) -> UserApplicationService:
    return UserApplicationService(SqlAlchemyUserRepository(db))


def get_planning_service(db: Session = Depends(get_db)) -> PlanningApplicationService:
    return PlanningApplicationService(SqlAlchemyPlanningRepository(db))


def get_variant_service(db: Session = Depends(get_db)) -> VariantApplicationService:
    return VariantApplicationService(SqlAlchemyVariantRepository(db))


def get_job_service(db: Session = Depends(get_db)) -> JobApplicationService:
    return JobApplicationService(SqlAlchemyJobRepository(db))


def get_practice_service(db: Session = Depends(get_db)) -> PracticeApplicationService:
    return PracticeApplicationService(lambda: SqlAlchemyUnitOfWork(db))


def get_practice_route_context(
    db: Session = Depends(get_db),
) -> SqlAlchemyPracticeRouteContext:
    return SqlAlchemyPracticeRouteContext(db)
