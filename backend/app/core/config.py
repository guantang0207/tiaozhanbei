from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "智学刷题 API"
    app_env: str = "development"
    api_prefix: str = "/api"
    database_url: str = "postgresql+psycopg://zhixue:zhixue@localhost:5432/zhixue"
    cors_origins: list[str] = ["http://localhost:5173"]
    upload_dir: Path = Path("./data/uploads")
    max_upload_bytes: int = 20 * 1024 * 1024
    max_course_upload_bytes: int = 100 * 1024 * 1024
    material_retention_days: int = 365
    max_docx_entries: int = 2000
    max_docx_uncompressed_bytes: int = 100 * 1024 * 1024
    max_docx_compression_ratio: int = 100
    max_docx_image_pixels: int = 40_000_000
    malware_scan_command: str | None = None
    malware_scan_timeout_seconds: int = 30
    auto_create_tables: bool = True
    session_cookie_name: str = "zhixue_session"
    csrf_cookie_name: str = "zhixue_csrf"
    session_ttl_seconds: int = 7 * 24 * 60 * 60
    session_cookie_secure: bool = False
    request_id_max_length: int = 80
    login_rate_limit_window_seconds: int = 5 * 60
    login_rate_limit_identity_ip: int = 5
    login_rate_limit_ip: int = 30
    login_failure_retention_seconds: int = 24 * 60 * 60
    job_retry_base_seconds: int = 2
    job_retry_max_seconds: int = 60
    job_retry_jitter_ratio: float = 0.2
    job_lease_seconds: int = 300
    worker_heartbeat_seconds: int = 5
    worker_stale_seconds: int = 30
    require_worker_heartbeat: bool = True
    knowledge_algorithm_provider: str = "default"
    kp_extract_path: Path = Path("../packages/kp_extract")
    kp_extract_timeout_seconds: int = 180
    kp_extract_max_parallel: int = 1
    spark_api_password: str | None = None
    spark_api_url: str = "https://spark-api-open.xf-yun.com/agent/v1/chat/completions"
    spark_model: str = "spark-x"
    spark_timeout_seconds: int = 60
    spark_max_retries: int = 2
    spark_evidence_char_limit: int = 12000
    variant_algorithm_provider: str = "diagnosis_dashscope"
    dashscope_api_key: str | None = None
    dashscope_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    dashscope_variant_model: str = "qwen-plus"
    dashscope_review_model: str = "qwen-plus"
    variant_timeout_seconds: int = Field(default=90, gt=0)
    variant_max_generation_rounds: int = Field(default=2, ge=1, le=2)
    variant_evidence_char_limit: int = Field(default=12000, gt=0)
    variant_min_review_score: float = Field(default=0.75, ge=0, le=1)

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_origins(cls, value: object) -> object:
        if isinstance(value, str) and not value.startswith("["):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("spark_api_password", mode="before")
    @classmethod
    def reject_placeholder_spark_password(cls, value: object) -> object:
        if value is None:
            return None
        normalized = str(value).strip()
        if normalized.casefold() in {
            "",
            "change-me",
            "your-api-password",
            "replace-with-xfyun-api-password",
        }:
            return None
        return normalized

    @field_validator(
        "variant_algorithm_provider",
        "dashscope_base_url",
        "dashscope_variant_model",
        "dashscope_review_model",
        mode="before",
    )
    @classmethod
    def normalize_variant_strings(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        normalized = value.strip()
        if not normalized:
            raise ValueError("variant configuration strings cannot be empty")
        return normalized

    @field_validator("dashscope_api_key", mode="before")
    @classmethod
    def reject_placeholder_dashscope_key(cls, value: object) -> object:
        if value is None:
            return None
        normalized = str(value).strip()
        folded = normalized.casefold().replace("_", "-")
        if (
            folded in {
                "",
                "change-me",
                "changeme",
                "your-api-key",
                "your-dashscope-api-key",
                "sk-your-dashscope-key",
                "placeholder",
                "none",
                "null",
            }
            or (folded.startswith("<") and folded.endswith(">") and "api" in folded)
        ):
            return None
        return normalized

    @field_validator(
        "variant_timeout_seconds",
        "variant_max_generation_rounds",
        "variant_evidence_char_limit",
        "variant_min_review_score",
        mode="before",
    )
    @classmethod
    def reject_boolean_variant_numbers(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("variant numeric configuration cannot be boolean")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
