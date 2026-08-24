from types import SimpleNamespace
import sys
import types

import pytest


# The probe only needs get_request_id for error logging. Keep this test importable
# in the dependency-light challenge environment where FastAPI is intentionally absent.
try:  # pragma: no cover - exercised when the optional dependency is installed
    import fastapi  # noqa: F401
except ModuleNotFoundError:  # pragma: no cover - environment-specific shim
    fastapi_module = types.ModuleType("fastapi")

    class HTTPException(Exception):
        def __init__(self, *, status_code: int, detail: str, headers=None) -> None:
            super().__init__(detail)
            self.status_code = status_code
            self.detail = detail
            self.headers = headers

    class Request:
        method = "GET"
        headers: dict[str, str] = {}
        state = SimpleNamespace()

    class Response:
        def set_cookie(self, *args, **kwargs) -> None:
            pass

        def delete_cookie(self, *args, **kwargs) -> None:
            pass

    fastapi_module.HTTPException = HTTPException
    fastapi_module.Depends = lambda value=None: value
    fastapi_module.Security = lambda value=None: value
    fastapi_module.Request = Request
    fastapi_module.Response = Response
    responses_module = types.ModuleType("fastapi.responses")

    class JSONResponse:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def render(self, _content):
            return b""

    responses_module.JSONResponse = JSONResponse
    security_module = types.ModuleType("fastapi.security")

    class APIKeyCookie:
        def __init__(self, *args, **kwargs) -> None:
            pass

    security_module.APIKeyCookie = APIKeyCookie
    sys.modules["fastapi"] = fastapi_module
    sys.modules["fastapi.responses"] = responses_module
    sys.modules["fastapi.security"] = security_module

from app.infrastructure.persistence import sqlalchemy_health
from app.algorithms import registry
from app.algorithms.defaults import EvidenceVariantGenerator
from app.infrastructure.algorithms.diagnosis_variant_adapter import DiagnosisVariantAdapter
from app.infrastructure.persistence.sqlalchemy_health import SqlAlchemyReadinessProbe


class ReadyDatabaseSession:
    def execute(self, _statement):
        return None

    def scalar(self, _statement):
        return "007"


def _settings(*, provider: str = "diagnosis_dashscope", key: str | None = "test-key"):
    return SimpleNamespace(
        variant_algorithm_provider=provider,
        dashscope_api_key=key,
        dashscope_variant_model="qwen-plus",
        spark_api_password="spark-test-key",
        require_worker_heartbeat=False,
        worker_stale_seconds=30,
    )


@pytest.mark.parametrize(
    ("provider", "key", "registered"),
    [
        ("diagnosis_dashscope", None, True),
        ("evidence_test", "test-key", True),
        ("unknown", "test-key", True),
        ("diagnosis_dashscope", "test-key", False),
    ],
)
def test_variant_readiness_requires_exact_provider_key_and_registry(
    monkeypatch, provider: str, key: str | None, registered: bool
) -> None:
    monkeypatch.setattr(
        sqlalchemy_health, "get_settings", lambda: _settings(provider=provider, key=key)
    )
    monkeypatch.setattr(
        sqlalchemy_health,
        "algorithm_status",
        lambda: {
            "knowledge_extraction": True,
            "practice_planning": True,
            "variant_generation": registered,
        },
    )

    result = SqlAlchemyReadinessProbe(ReadyDatabaseSession()).check()

    assert result.ready is False
    assert result.checks["algorithms"]["variant_generation"] is False


def test_variant_readiness_is_true_when_all_existing_and_variant_checks_pass(
    monkeypatch,
) -> None:
    class Service:
        def generate(self, *args, **kwargs):
            raise AssertionError("readiness must not invoke generation")

    adapter = DiagnosisVariantAdapter(Service())
    monkeypatch.setattr(registry, "variant_generator", registry.variant_generator)
    monkeypatch.setattr(registry, "_variant_registration", registry._variant_registration)
    registry.register_variant_generator(
        adapter,
        provider="diagnosis_dashscope",
        model="qwen-plus",
        production_ready=True,
    )
    monkeypatch.setattr(sqlalchemy_health, "get_settings", _settings)
    monkeypatch.setattr(
        sqlalchemy_health,
        "algorithm_status",
        lambda: {
            "knowledge_extraction": True,
            "practice_planning": True,
            "variant_generation": True,
        },
    )
    result = SqlAlchemyReadinessProbe(ReadyDatabaseSession()).check()

    assert result.ready is True
    assert result.checks["database"] is True
    assert result.checks["migration"] is True
    assert result.checks["externalServices"]["spark"]["configured"] is True
    assert result.checks["worker"]["ready"] is True
    assert result.checks["algorithms"]["variant_generation"] is True


def test_evidence_generator_is_never_production_ready_even_with_production_settings(
    monkeypatch,
) -> None:
    monkeypatch.setattr(registry, "variant_generator", registry.variant_generator)
    monkeypatch.setattr(registry, "_variant_registration", registry._variant_registration)
    registry.register_variant_generator(
        EvidenceVariantGenerator(),
        provider="evidence_test",
        model="deterministic",
        production_ready=False,
    )
    monkeypatch.setattr(sqlalchemy_health, "get_settings", _settings)

    result = SqlAlchemyReadinessProbe(ReadyDatabaseSession()).check()

    assert result.ready is False
    assert result.checks["algorithms"]["variant_generation"] is False
