from fastapi import FastAPI

from app.bootstrap.factory import create_app


def test_application_factory_returns_independent_configured_apps() -> None:
    first = create_app()
    second = create_app()

    assert isinstance(first, FastAPI)
    assert first is not second
    assert first.title
    assert str(first.url_path_for("health")) == "/api/health"
    assert first.exception_handlers
