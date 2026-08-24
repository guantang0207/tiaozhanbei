from fastapi import APIRouter, Depends

from app.application.planning.services import PlanningApplicationService
from app.api.dependencies import get_planning_service
from app.core.auth import require_session
from app.core.http import ApiJSONResponse


router = APIRouter(
    default_response_class=ApiJSONResponse,
    dependencies=[Depends(require_session)],
)


@router.get("/courses/{course_id}/plan")
def get_plan(
    course_id: str,
    service: PlanningApplicationService = Depends(get_planning_service),
) -> dict:
    return service.get_plan(course_id)
