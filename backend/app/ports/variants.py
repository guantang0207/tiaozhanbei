from typing import Protocol


class VariantRepository(Protocol):
    def list_variants(self, question_id: str) -> list[dict]: ...

    def submit_variant(
        self,
        *,
        variant_id: str,
        answer: str | None,
        action: str,
        used_hint: bool,
        client_attempt_id: str | None,
        request_value: dict,
    ) -> dict: ...
