from fastapi.testclient import TestClient
import pytest

from app.core.config import Settings, get_settings
from app.main import app


@pytest.mark.parametrize(
    "value",
    [
        "",
        "replace-with-xfyun-api-password",
        "change-me",
        "your-api-password",
    ],
)
def test_placeholder_spark_password_is_treated_as_missing(value: str) -> None:
    settings = Settings(spark_api_password=value, _env_file=None)

    assert settings.spark_api_password is None


def test_health_reports_missing_spark_configuration(monkeypatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "spark_api_password", None)

    with TestClient(app) as client:
        response = client.get("/api/health")

    assert response.status_code == 503
    checks = response.json()["data"]["checks"]
    assert checks["algorithms"]["practice_planning"] is True
    assert checks["externalServices"]["spark"] == {
        "required": True,
        "configured": False,
    }


def test_health_reports_configured_spark_dependency() -> None:
    with TestClient(app) as client:
        response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json()["data"]["checks"]["externalServices"]["spark"] == {
        "required": True,
        "configured": True,
    }
