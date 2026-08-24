"""Runtime registry for pluggable algorithm implementations."""

from dataclasses import dataclass, field
from typing import cast

from app.algorithms.contracts import (
    AlgorithmNotConfigured,
    KnowledgeExtractor,
    PracticePlanner,
    VariantGenerator,
)


class UnconfiguredKnowledgeExtractor:
    def extract_and_split(self, **_: object):
        raise AlgorithmNotConfigured("知识提取与切分算法尚未注册")


class UnconfiguredPracticePlanner:
    def generate(self, **_: object):
        raise AlgorithmNotConfigured("练习规划与题目生成算法尚未注册")


class UnconfiguredVariantGenerator:
    def generate(self, **_: object):
        raise AlgorithmNotConfigured("变式练习算法尚未注册")


knowledge_extractor = cast(KnowledgeExtractor, UnconfiguredKnowledgeExtractor())
practice_planner = cast(PracticePlanner, UnconfiguredPracticePlanner())
variant_generator = cast(VariantGenerator, UnconfiguredVariantGenerator())


@dataclass(frozen=True, slots=True)
class VariantRegistrationIdentity:
    provider: str
    model: str
    production_ready: bool
    implementation_type: type[object]
    implementation: object = field(repr=False, compare=False)


_variant_registration: VariantRegistrationIdentity | None = None


def algorithm_status() -> dict[str, bool]:
    return {
        "knowledge_extraction": not isinstance(
            knowledge_extractor, UnconfiguredKnowledgeExtractor
        ),
        "practice_planning": not isinstance(practice_planner, UnconfiguredPracticePlanner),
        "variant_generation": not isinstance(variant_generator, UnconfiguredVariantGenerator),
    }


def register_knowledge_extractor(implementation: KnowledgeExtractor) -> None:
    if not isinstance(implementation, KnowledgeExtractor):
        raise TypeError("knowledge extractor must implement extract_and_split")
    global knowledge_extractor
    knowledge_extractor = implementation


def register_practice_planner(implementation: PracticePlanner) -> None:
    if not isinstance(implementation, PracticePlanner):
        raise TypeError("practice planner must implement generate")
    global practice_planner
    practice_planner = implementation


def register_variant_generator(
    implementation: VariantGenerator,
    *,
    provider: str = "",
    model: str = "",
    production_ready: bool = False,
) -> None:
    if not isinstance(implementation, VariantGenerator):
        raise TypeError("variant generator must implement generate")
    normalized_provider = provider.strip() if isinstance(provider, str) else ""
    normalized_model = model.strip() if isinstance(model, str) else ""
    if production_ready:
        from app.infrastructure.algorithms.diagnosis_variant_adapter import (
            DiagnosisVariantAdapter,
        )

        if (
            not isinstance(implementation, DiagnosisVariantAdapter)
            or normalized_provider != "diagnosis_dashscope"
            or not normalized_model
        ):
            raise TypeError(
                "production variant registration requires DiagnosisVariantAdapter identity"
            )
    global variant_generator, _variant_registration
    variant_generator = implementation
    _variant_registration = VariantRegistrationIdentity(
        provider=normalized_provider,
        model=normalized_model,
        production_ready=production_ready,
        implementation_type=type(implementation),
        implementation=implementation,
    )


def variant_registration_identity() -> VariantRegistrationIdentity | None:
    identity = _variant_registration
    if identity is None or identity.implementation is not variant_generator:
        return None
    return identity


def mark_variant_generator_unconfigured() -> None:
    global variant_generator, _variant_registration
    variant_generator = cast(VariantGenerator, UnconfiguredVariantGenerator())
    _variant_registration = None
