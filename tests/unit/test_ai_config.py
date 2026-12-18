import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from app.ai.config import AISettings, get_ai_settings
from app.shared.constants import (
    AI_DEFAULT_MAX_OUTPUT_TOKENS,
    AI_DEFAULT_MAX_RETRIES,
    AI_DEFAULT_MODEL,
    AI_DEFAULT_TIMEOUT_SECONDS,
)


@pytest.fixture(autouse=True)
def isolate_ai_environment(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> Iterator[None]:
    """Isolate AI tests from local configuration and credentials."""

    for name in tuple(os.environ):
        if name.upper().startswith("ENGOPS_AI_"):
            monkeypatch.delenv(name, raising=False)

    monkeypatch.chdir(tmp_path)

    get_ai_settings.cache_clear()

    try:
        yield
    finally:
        get_ai_settings.cache_clear()


def test_ai_defaults() -> None:
    """Verify the default AI configuration."""

    settings = AISettings(_env_file=None)

    assert settings.enabled is False
    assert settings.provider == "openai"

    assert settings.model_name == AI_DEFAULT_MODEL
    assert settings.api_key is None

    assert settings.timeout_seconds == AI_DEFAULT_TIMEOUT_SECONDS

    assert settings.max_output_tokens == AI_DEFAULT_MAX_OUTPUT_TOKENS

    assert settings.max_retries == AI_DEFAULT_MAX_RETRIES


def test_enabled_ai_with_credentials() -> None:
    """Allow AI functionality when credentials are provided."""

    settings = AISettings(
        _env_file=None,
        enabled=True,
        api_key=SecretStr("test-key-not-a-real-credential"),
    )

    assert settings.enabled is True
    assert settings.api_key is not None

    assert settings.api_key.get_secret_value() == "test-key-not-a-real-credential"


@pytest.mark.parametrize(
    "api_key",
    [
        None,
        SecretStr(""),
        SecretStr("   "),
    ],
)
def test_enabled_ai_requires_credentials(
    api_key: SecretStr | None,
) -> None:
    """Reject enabled AI without usable credentials."""

    with pytest.raises(
        ValidationError,
        match="AI requires a non-empty API key",
    ):
        AISettings(
            _env_file=None,
            enabled=True,
            api_key=api_key,
        )


def test_unsupported_provider() -> None:
    """Reject unsupported AI providers."""

    with pytest.raises(ValidationError):
        AISettings(
            _env_file=None,
            provider="unsupported",
        )


def test_blank_model_name() -> None:
    """Reject an empty or whitespace-only model name."""

    with pytest.raises(ValidationError):
        AISettings(
            _env_file=None,
            model_name="   ",
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("timeout_seconds", 0),
        ("timeout_seconds", 121),
        ("max_output_tokens", 255),
        ("max_output_tokens", 16385),
        ("max_retries", -1),
        ("max_retries", 4),
    ],
)
def test_invalid_ai_limits(
    field: str,
    value: int,
) -> None:
    """Reject configuration outside supported limits."""

    with pytest.raises(ValidationError) as error:
        AISettings(
            _env_file=None,
            **{field: value},
        )

    assert error.value.errors()[0]["loc"] == (field,)


def test_environment_variable_overrides(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify that environment variables override defaults."""

    monkeypatch.setenv(
        "ENGOPS_AI_ENABLED",
        "true",
    )

    monkeypatch.setenv(
        "ENGOPS_AI_MODEL_NAME",
        "test-model",
    )

    monkeypatch.setenv(
        "ENGOPS_AI_API_KEY",
        "fake-environment-key",
    )

    monkeypatch.setenv(
        "ENGOPS_AI_TIMEOUT_SECONDS",
        "45",
    )

    monkeypatch.setenv(
        "ENGOPS_AI_MAX_OUTPUT_TOKENS",
        "2048",
    )

    monkeypatch.setenv(
        "ENGOPS_AI_MAX_RETRIES",
        "1",
    )

    settings = AISettings(_env_file=None)

    assert settings.enabled is True
    assert settings.model_name == "test-model"

    assert settings.api_key is not None

    assert settings.api_key.get_secret_value() == "fake-environment-key"

    assert settings.timeout_seconds == 45
    assert settings.max_output_tokens == 2048
    assert settings.max_retries == 1


def test_dotenv_and_environment_precedence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify dotenv loading and environment precedence."""

    Path(".env.ai").write_text(
        "ENGOPS_AI_MODEL_NAME=file-model\nENGOPS_AI_TIMEOUT_SECONDS=40\n",
        encoding="utf-8",
    )

    monkeypatch.setenv(
        "ENGOPS_AI_MODEL_NAME",
        "environment-model",
    )

    settings = AISettings()

    assert settings.model_name == "environment-model"
    assert settings.timeout_seconds == 40


def test_secret_is_hidden() -> None:
    """Verify that credentials are not exposed in representations."""

    secret = "fake-secret-not-a-real-key"

    settings = AISettings(
        _env_file=None,
        api_key=SecretStr(secret),
    )

    assert secret not in repr(settings)
    assert secret not in settings.model_dump_json()


def test_settings_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify that configuration instances are cached."""

    monkeypatch.setenv(
        "ENGOPS_AI_MODEL_NAME",
        "first-model",
    )

    first = get_ai_settings()

    monkeypatch.setenv(
        "ENGOPS_AI_MODEL_NAME",
        "second-model",
    )

    assert get_ai_settings() is first
    assert first.model_name == "first-model"

    get_ai_settings.cache_clear()

    second = get_ai_settings()

    assert second is not first
    assert second.model_name == "second-model"
