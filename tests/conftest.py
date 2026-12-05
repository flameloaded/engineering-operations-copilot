from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import create_app

SETTINGS_ENVIRONMENT_VARIABLES = (
    "ENGOPS_APP_NAME",
    "ENGOPS_APP_ENV",
    "ENGOPS_DEBUG",
    "ENGOPS_LOG_LEVEL",
)


@pytest.fixture(autouse=True)
def isolate_settings_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[None]:
    """Prevent configuration state from leaking between tests."""

    for variable in SETTINGS_ENVIRONMENT_VARIABLES:
        monkeypatch.delenv(
            variable,
            raising=False,
        )

    get_settings.cache_clear()

    try:
        yield
    finally:
        get_settings.cache_clear()


@pytest.fixture
def testing_settings() -> Settings:
    """Provide deterministic settings for automated tests."""

    return Settings(
        _env_file=None,
        app_name="AI Engineering Operations Copilot",
        app_env="testing",
        debug=False,
        log_level="INFO",
    )


@pytest.fixture
def api_app(
    testing_settings: Settings,
) -> FastAPI:
    """Create a fresh application instance for each test."""

    return create_app(testing_settings)


@pytest.fixture
def api_client(
    api_app: FastAPI,
) -> Iterator[TestClient]:
    """Provide an HTTP client with application lifecycle management."""

    with TestClient(api_app) as client:
        yield client


@pytest.fixture
def error_client(
    api_app: FastAPI,
) -> Iterator[TestClient]:
    """Provide a client for inspecting unexpected error responses."""

    with TestClient(
        api_app,
        raise_server_exceptions=False,
    ) as client:
        yield client
