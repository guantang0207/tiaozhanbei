from dataclasses import dataclass

from app.ports.variants import VariantRepository


@dataclass(frozen=True, slots=True)
class SubmitVariantCommand:
    variant_id: str
    answer: str | None
    action: str
    used_hint: bool
    client_attempt_id: str | None
    request_value: dict


class VariantApplicationService:
    def __init__(self, repository: VariantRepository) -> None:
        self._repository = repository

    def list_variants(self, question_id: str) -> list[dict]:
        return self._repository.list_variants(question_id)

    def submit(self, command: SubmitVariantCommand) -> dict:
        return self._repository.submit_variant(
            variant_id=command.variant_id,
            answer=command.answer,
            action=command.action,
            used_hint=command.used_hint,
            client_attempt_id=command.client_attempt_id,
            request_value=command.request_value,
        )
