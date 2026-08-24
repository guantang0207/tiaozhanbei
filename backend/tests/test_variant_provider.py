import pytest
from pydantic import ValidationError

from app.algorithms import provider, registry
from app.algorithms.contracts import AlgorithmNotConfigured
from app.algorithms.defaults import EvidenceVariantGenerator
from app.core.config import Settings
from app.infrastructure.algorithms.diagnosis_variant_adapter import DiagnosisVariantAdapter
from diagnosis_variant.errors import ProviderNotConfigured
from diagnosis_variant.generator import dashscope


@pytest.fixture(autouse=True)
def restore_variant_registry(monkeypatch):
    monkeypatch.setattr(registry, "variant_generator", registry.variant_generator)
    monkeypatch.setattr(registry, "_variant_registration", registry._variant_registration)


class FakeService:
    def generate(self, problem, count, constraints, on_progress=None):
        raise AssertionError("provider registration must not call generation")


def settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "app_env": "development",
        "variant_algorithm_provider": "diagnosis_dashscope",
        "dashscope_api_key": "test-key",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def test_production_provider_registers_only_diagnosis_adapter(monkeypatch) -> None:
    configured = settings()
    built = DiagnosisVariantAdapter(FakeService())
    monkeypatch.setattr(provider, "get_settings", lambda: configured)
    monkeypatch.setattr(provider, "build_diagnosis_variant_adapter", lambda _: built)

    provider.configure_algorithms()

    assert registry.variant_generator is built
    assert type(registry.variant_generator).__name__ == "DiagnosisVariantAdapter"
    identity = registry.variant_registration_identity()
    assert identity is not None
    assert identity.implementation is built
    assert identity.implementation_type is DiagnosisVariantAdapter
    assert identity.provider == "diagnosis_dashscope"
    assert identity.model == "qwen-plus"
    assert identity.production_ready is True


def test_knowledge_provider_branch_does_not_skip_variant_registration(monkeypatch) -> None:
    configured = settings(knowledge_algorithm_provider="kp_extract")
    built = DiagnosisVariantAdapter(FakeService())
    fake_knowledge = object()
    monkeypatch.setattr(provider, "get_settings", lambda: configured)
    monkeypatch.setattr(provider, "KpExtractAdapter", lambda: fake_knowledge)
    monkeypatch.setattr(provider, "register_knowledge_extractor", lambda value: None)
    monkeypatch.setattr(provider, "build_diagnosis_variant_adapter", lambda _: built)

    provider.configure_algorithms()

    assert registry.variant_generator is built


def test_evidence_generator_is_registered_only_by_explicit_test_provider(monkeypatch) -> None:
    configured = settings(
        app_env="test",
        variant_algorithm_provider="evidence_test",
        dashscope_api_key=None,
    )
    monkeypatch.setattr(provider, "get_settings", lambda: configured)

    provider.configure_algorithms()

    assert isinstance(registry.variant_generator, EvidenceVariantGenerator)
    identity = registry.variant_registration_identity()
    assert identity is not None
    assert identity.provider == "evidence_test"
    assert identity.model == "deterministic"
    assert identity.production_ready is False


@pytest.mark.parametrize(
    ("app_env", "variant_provider"),
    [("production", "evidence_test"), ("development", "unknown")],
)
def test_variant_provider_fails_closed(app_env: str, variant_provider: str, monkeypatch) -> None:
    configured = settings(
        app_env=app_env,
        variant_algorithm_provider=variant_provider,
        dashscope_api_key=None,
    )
    monkeypatch.setattr(provider, "get_settings", lambda: configured)

    with pytest.raises(ValueError, match="unknown or forbidden variant provider"):
        provider.configure_algorithms()

    assert registry.variant_registration_identity() is None


def test_builder_creates_separate_variant_and_review_clients(monkeypatch) -> None:
    configured = settings(
        dashscope_base_url="https://dashscope.example/v1",
        dashscope_variant_model="qwen-variant",
        dashscope_review_model="qwen-review",
        variant_timeout_seconds=47,
        variant_max_generation_rounds=1,
        variant_evidence_char_limit=321,
        variant_min_review_score=0.83,
    )
    clients: list[tuple[object, dict[str, object]]] = []
    service_calls: list[tuple[object, dict[str, object]]] = []

    class FakeClient:
        def __init__(self, **kwargs: object) -> None:
            clients.append((self, kwargs))

    class BuiltService:
        def __init__(self, llm: object, **kwargs: object) -> None:
            service_calls.append((llm, kwargs))

        def generate(self, problem, count, constraints, on_progress=None):
            raise AssertionError("builder must not call generation")

    monkeypatch.setattr(provider, "DashScopeStructuredLLM", FakeClient)
    monkeypatch.setattr(provider, "VariantGenerationService", BuiltService)

    adapter = provider.build_diagnosis_variant_adapter(configured)

    assert isinstance(adapter, DiagnosisVariantAdapter)
    assert [kwargs["model"] for _, kwargs in clients] == ["qwen-variant", "qwen-review"]
    assert all(
        kwargs == {
            "api_key": "test-key",
            "base_url": "https://dashscope.example/v1",
            "model": model,
            "timeout_seconds": 47,
        }
        for (_, kwargs), model in zip(clients, ["qwen-variant", "qwen-review"], strict=True)
    )
    assert service_calls == [
        (
            clients[0][0],
            {
                "review_llm": clients[1][0],
                "max_generation_rounds": 1,
                "min_review_score": 0.83,
            },
        )
    ]


def test_real_builder_fails_closed_when_dashscope_key_is_missing() -> None:
    configured = settings(dashscope_api_key=None)

    with pytest.raises(ProviderNotConfigured, match="API_KEY"):
        provider.build_diagnosis_variant_adapter(configured)


def test_real_builder_fails_closed_when_sdk_is_missing(monkeypatch) -> None:
    configured = settings(dashscope_api_key="test-key")
    monkeypatch.setattr(dashscope, "_openai", None)

    with pytest.raises(ProviderNotConfigured, match="SDK"):
        provider.build_diagnosis_variant_adapter(configured)


@pytest.mark.parametrize("failure", ["missing-key", "missing-sdk"])
def test_configuration_marks_variant_unready_instead_of_crashing_startup(
    monkeypatch, failure: str
) -> None:
    configured = settings(dashscope_api_key=None if failure == "missing-key" else "test-key")
    original = registry.variant_generator
    monkeypatch.setattr(registry, "variant_generator", original)
    monkeypatch.setattr(provider, "get_settings", lambda: configured)
    if failure == "missing-sdk":
        monkeypatch.setattr(
            provider,
            "build_diagnosis_variant_adapter",
            lambda _settings: (_ for _ in ()).throw(ProviderNotConfigured("SDK missing")),
        )

    provider.configure_algorithms()

    assert registry.algorithm_status()["variant_generation"] is False
    assert registry.variant_registration_identity() is None
    with pytest.raises(AlgorithmNotConfigured, match="尚未注册"):
        registry.variant_generator.generate()


def test_repeated_configuration_replaces_previous_adapter_when_key_disappears(
    monkeypatch,
) -> None:
    original = registry.variant_generator
    monkeypatch.setattr(registry, "variant_generator", original)
    built = DiagnosisVariantAdapter(FakeService())
    configured = settings()
    monkeypatch.setattr(provider, "get_settings", lambda: configured)
    monkeypatch.setattr(provider, "build_diagnosis_variant_adapter", lambda _: built)
    provider.configure_algorithms()
    assert registry.algorithm_status()["variant_generation"] is True

    monkeypatch.setattr(provider, "get_settings", lambda: settings(dashscope_api_key=None))
    monkeypatch.setattr(
        provider,
        "build_diagnosis_variant_adapter",
        lambda _settings: (_ for _ in ()).throw(ProviderNotConfigured("missing key")),
    )
    provider.configure_algorithms()

    assert registry.algorithm_status()["variant_generation"] is False
    assert registry.variant_registration_identity() is None


@pytest.mark.parametrize(
    "value",
    ["", "  ", "change-me", "YOUR_API_KEY", "your-dashscope-api-key", "<api_key>"],
)
def test_settings_normalizes_placeholder_dashscope_keys(value: str) -> None:
    assert settings(dashscope_api_key=value).dashscope_api_key is None


def test_variant_settings_trim_strings_and_define_production_defaults() -> None:
    configured = settings(
        variant_algorithm_provider=" diagnosis_dashscope ",
        dashscope_api_key=" test-key ",
        dashscope_base_url=" https://dashscope.example/v1 ",
        dashscope_variant_model=" qwen-v ",
        dashscope_review_model=" qwen-r ",
    )

    assert configured.variant_algorithm_provider == "diagnosis_dashscope"
    assert configured.dashscope_api_key == "test-key"
    assert configured.dashscope_base_url == "https://dashscope.example/v1"
    assert configured.dashscope_variant_model == "qwen-v"
    assert configured.dashscope_review_model == "qwen-r"
    defaults = Settings(_env_file=None)
    assert defaults.variant_algorithm_provider == "diagnosis_dashscope"
    assert defaults.variant_max_generation_rounds in {1, 2}
    assert defaults.variant_evidence_char_limit > 0
    assert 0 <= defaults.variant_min_review_score <= 1


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("variant_algorithm_provider", " "),
        ("dashscope_base_url", ""),
        ("dashscope_variant_model", " "),
        ("dashscope_review_model", ""),
        ("variant_timeout_seconds", 0),
        ("variant_max_generation_rounds", 0),
        ("variant_max_generation_rounds", 3),
        ("variant_evidence_char_limit", 0),
        ("variant_min_review_score", -0.01),
        ("variant_min_review_score", 1.01),
        ("variant_timeout_seconds", True),
        ("variant_max_generation_rounds", True),
        ("variant_evidence_char_limit", True),
        ("variant_min_review_score", True),
    ],
)
def test_variant_settings_reject_invalid_boundaries(field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        settings(**{field: value})
