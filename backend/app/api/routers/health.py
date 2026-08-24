from fastapi import APIRouter, Depends

from app.application.health.services import HealthApplicationService
from app.api.dependencies import get_health_service
from app.core.http import ApiJSONResponse


router = APIRouter(default_response_class=ApiJSONResponse)


@router.get("/health")
def health(service: HealthApplicationService = Depends(get_health_service)) -> dict:
    return service.readiness()
