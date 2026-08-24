from __future__ import annotations

from app.algorithms.defaults import EvidenceVariantGenerator, register_default_algorithms
from app.algorithms.kp_extract_adapter import KpExtractAdapter
from app.algorithms.registry import (
    mark_variant_generator_unconfigured,
    register_knowledge_extractor,
    register_variant_generator,
)
from app.algorithms.spark_questions import (
    SparkConfigurationError,
    SparkQuestionClient,
    SparkQuestionGenerator,
)
from app.core.config import get_settings
from app.infrastructure.algorithms.diagnosis_variant_adapter import DiagnosisVariantAdapter
from diagnosis_variant.generator import DashScopeStructuredLLM
from diagnosis_variant.errors import ProviderNotConfigured
from diagnosis_variant.service import VariantGenerationService


class _MissingSparkPasswordClient:
    def complete(self, messages: list[dict[str, str]]) -> str:
        del messages
        raise SparkConfigurationError("SPARK_API_PASSWORD 未配置")


def build_diagnosis_variant_adapter(settings) -> DiagnosisVariantAdapter:
    shared = {
        "api_key": settings.dashscope_api_key,
        "base_url": settings.dashscope_base_url,
        "timeout_seconds": settings.variant_timeout_seconds,
    }
    variant_llm = DashScopeStructuredLLM(
        **shared,
        model=settings.dashscope_variant_model,
    )
    review_llm = DashScopeStructuredLLM(
        **shared,
        model=settings.dashscope_review_model,
    )
    service = VariantGenerationService(
        variant_llm,
        review_llm=review_llm,
        max_generation_rounds=settings.variant_max_generation_rounds,
        min_review_score=settings.variant_min_review_score,
    )
    return DiagnosisVariantAdapter(
        service,
        provider=settings.variant_algorithm_provider,
        model=settings.dashscope_variant_model,
        evidence_char_limit=settings.variant_evidence_char_limit,
    )


def configure_algorithms() -> None:
    settings = get_settings()
    spark_client = (
        SparkQuestionClient(
            api_password=settings.spark_api_password,
            api_url=settings.spark_api_url,
            model=settings.spark_model,
            timeout_seconds=settings.spark_timeout_seconds,
        )
        if settings.spark_api_password
        else _MissingSparkPasswordClient()
    )
    question_generator = SparkQuestionGenerator(
        spark_client,
        max_retries=settings.spark_max_retries,
        evidence_char_limit=settings.spark_evidence_char_limit,
    )
    register_default_algorithms(question_generator)
    if settings.knowledge_algorithm_provider == "kp_extract":
        register_knowledge_extractor(KpExtractAdapter())
    elif settings.knowledge_algorithm_provider != "default":
        raise ValueError(
            f"unknown knowledge algorithm provider: {settings.knowledge_algorithm_provider}"
        )

    if settings.variant_algorithm_provider == "diagnosis_dashscope":
        try:
            register_variant_generator(
                build_diagnosis_variant_adapter(settings),
                provider="diagnosis_dashscope",
                model=settings.dashscope_variant_model,
                production_ready=True,
            )
        except ProviderNotConfigured:
            mark_variant_generator_unconfigured()
    elif settings.variant_algorithm_provider == "evidence_test" and settings.app_env == "test":
        register_variant_generator(
            EvidenceVariantGenerator(),
            provider="evidence_test",
            model="deterministic",
            production_ready=False,
        )
    else:
        mark_variant_generator_unconfigured()
        raise ValueError(
            "unknown or forbidden variant provider: "
            f"{settings.variant_algorithm_provider}"
        )
