from __future__ import annotations

from app.algorithms.defaults import register_default_algorithms
from app.algorithms.kp_extract_adapter import KpExtractAdapter
from app.algorithms.registry import register_knowledge_extractor
from app.algorithms.spark_questions import (
    SparkConfigurationError,
    SparkQuestionClient,
    SparkQuestionGenerator,
)
from app.core.config import get_settings


class _MissingSparkPasswordClient:
    def complete(self, messages: list[dict[str, str]]) -> str:
        del messages
        raise SparkConfigurationError("SPARK_API_PASSWORD 未配置")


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
    if settings.knowledge_algorithm_provider == "default":
        return
    if settings.knowledge_algorithm_provider == "kp_extract":
        register_knowledge_extractor(KpExtractAdapter())
        return
    raise ValueError(
        f"unknown knowledge algorithm provider: {settings.knowledge_algorithm_provider}"
    )
