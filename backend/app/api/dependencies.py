from app.application.auth.services import AuthApplicationService
from app.application.courses.services import CourseApplicationService
from app.application.health.services import HealthApplicationService
from app.application.jobs.services import JobApplicationService
from app.application.planning.services import PlanningApplicationService
from app.application.practice.services import PracticeApplicationService
from app.application.review.services import ReviewApplicationService
from app.application.users.services import UserApplicationService
from app.application.variants.services import VariantApplicationService
from app.ports.practice_http import PracticeRouteContext


def get_auth_service() -> AuthApplicationService:
    raise RuntimeError("auth service dependency is not configured")


def get_health_service() -> HealthApplicationService:
    raise RuntimeError("health service dependency is not configured")


def get_course_service() -> CourseApplicationService:
    raise RuntimeError("course service dependency is not configured")


def get_review_service() -> ReviewApplicationService:
    raise RuntimeError("review service dependency is not configured")


def get_user_service() -> UserApplicationService:
    raise RuntimeError("user service dependency is not configured")


def get_planning_service() -> PlanningApplicationService:
    raise RuntimeError("planning service dependency is not configured")


def get_variant_service() -> VariantApplicationService:
    raise RuntimeError("variant service dependency is not configured")


def get_job_service() -> JobApplicationService:
    raise RuntimeError("job service dependency is not configured")


def get_practice_service() -> PracticeApplicationService:
    raise RuntimeError("practice service dependency is not configured")


def get_practice_route_context() -> PracticeRouteContext:
    raise RuntimeError("practice route context dependency is not configured")
