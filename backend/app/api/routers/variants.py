from fastapi import APIRouter, Depends

from app.application.variants.services import SubmitVariantCommand, VariantApplicationService
from app.api.dependencies import get_variant_service
from app.core.auth import require_session
from app.core.http import ApiJSONResponse
from app.schemas import SimpleAnswer


router = APIRouter(
    default_response_class=ApiJSONResponse,
    dependencies=[Depends(require_session)],
)


@router.get("/questions/{question_id}/variants")
def variants(
    question_id: str,
    service: VariantApplicationService = Depends(get_variant_service),
) -> list[dict]:
    return service.list_variants(question_id)


@router.post("/variants/{variant_id}/submit")
def submit_variant(
    variant_id: str,
    payload: SimpleAnswer,
    service: VariantApplicationService = Depends(get_variant_service),
) -> dict:
    return service.submit(
        SubmitVariantCommand(
            variant_id=variant_id,
            answer=payload.answer,
            action=payload.action,
            used_hint=payload.usedHint,
            client_attempt_id=payload.clientAttemptId,
            request_value=payload.model_dump(),
        )
    )
