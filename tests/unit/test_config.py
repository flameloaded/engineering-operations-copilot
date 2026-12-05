import pytest
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.main import create_app


@pytest.fixture(autouse=True)
def isolate_environment(monkeypatch: pytest.MonkeyPatch):
    """Isolate tests from local environment configuration."""

    for name in (
        "ENGOPS_APP_NAME",
        "ENGOPS_APP_ENV",
        "ENGOPS_DEBUG",
        "ENGOPS_LOG_LEVEL",
    ):
        monkeypatch.delenv(name, raising=False)

    get_settings.cache_clear()

    yield

    get_settings.cache_clear()


def test_default_settings() -> None:
    """Verify the application's default configuration."""

    settings = Settings(_env_file=None)

    assert settings.app_name == "AI Engineering Operations Copilot"
    assert settings.app_env == "development"
    assert settings.debug is False
    assert settings.log_level == "INFO"
    assert settings.is_production is False


def test_environment_variable_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Environment variables should override default settings."""

    monkeypatch.setenv("ENGOPS_APP_ENV", "testing")
    monkeypatch.setenv("ENGOPS_LOG_LEVEL", "DEBUG")

    settings = Settings(_env_file=None)

    assert settings.app_env == "testing"
    assert settings.log_level == "DEBUG"


def test_invalid_environment_is_rejected() -> None:
    """Unsupported application environments should fail validation."""

    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            app_env="invalid",
        )


def test_production_debug_is_rejected() -> None:
    """Production must never run with debug mode enabled."""

    with pytest.raises(
        ValidationError,
        match="Debug mode must be disabled in production",
    ):
        Settings(
            _env_file=None,
            app_env="production",
            debug=True,
        )


def test_settings_are_cached() -> None:
    """Repeated calls should reuse the same settings instance."""

    first = get_settings()
    second = get_settings()

    assert first is second


def test_application_uses_custom_settings() -> None:
    """The application factory should accept custom configuration."""

    settings = Settings(
        _env_file=None,
        app_name="Engineering Copilot Test",
        app_env="testing",
    )

    application = create_app(settings)

    assert application.title == "Engineering Copilot Test"
    assert application.debug is False
    assert application.state.settings is settings
