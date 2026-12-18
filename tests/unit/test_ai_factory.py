from unittest.mock import patch

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import SecretStr

from app.ai.config import AISettings
from app.ai.exceptions import (
    AIConfigurationError,
    AIDisabledError,
    UnsupportedAIProviderError,
)
from app.ai.factory import create_chat_model, get_llm_provider
from app.ai.providers.base import LLMProvider
from app.ai.providers.openai import OpenAIProvider
from app.shared.constants import (
    AI_CONFIGURATION_ERROR_CODE,
    AI_DISABLED_ERROR_CODE,
    AI_PROVIDER_OPENAI,
    AI_PROVIDER_UNSUPPORTED_ERROR_CODE,
)


@pytest.fixture
def enabled_ai_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> AISettings:
    """Provide explicit settings without real credentials."""

    import os

    for name in tuple(os.environ):
        if name.upper().startswith("ENGOPS_AI_"):
            monkeypatch.delenv(name, raising=False)

    return AISettings(
        _env_file=None,
        enabled=True,
        provider=AI_PROVIDER_OPENAI,
        model_name="test-model",
        api_key=SecretStr("fake-test-key"),
        timeout_seconds=45,
        max_output_tokens=2048,
        max_retries=1,
    )


def test_provider_interface_is_abstract() -> None:
    """Prevent direct construction of the abstract provider."""

    assert LLMProvider.__abstractmethods__ == frozenset({"_build_model"})


def test_openai_provider_selection() -> None:
    """Resolve the supported OpenAI provider."""

    provider = get_llm_provider(AI_PROVIDER_OPENAI)

    assert isinstance(provider, LLMProvider)
    assert isinstance(provider, OpenAIProvider)


def test_unsupported_provider() -> None:
    """Reject unsupported provider identifiers."""

    with pytest.raises(UnsupportedAIProviderError) as error:
        get_llm_provider("unsupported")

    assert error.value.status_code == 503

    assert error.value.code == AI_PROVIDER_UNSUPPORTED_ERROR_CODE


def test_disabled_ai_rejects_model_creation(
    enabled_ai_settings: AISettings,
) -> None:
    """Prevent model construction when AI is disabled."""

    settings = enabled_ai_settings.model_copy(update={"enabled": False})

    with patch("app.ai.providers.openai.ChatOpenAI") as chat_model:
        with pytest.raises(AIDisabledError) as error:
            create_chat_model(settings)

        chat_model.assert_not_called()

    assert error.value.status_code == 503
    assert error.value.code == AI_DISABLED_ERROR_CODE


@pytest.mark.parametrize(
    "api_key",
    [
        None,
        SecretStr(""),
        SecretStr("   "),
    ],
)
def test_provider_rejects_missing_credentials(
    enabled_ai_settings: AISettings,
    api_key: SecretStr | None,
) -> None:
    """Reject invalid settings at the provider boundary."""

    settings = enabled_ai_settings.model_copy(update={"api_key": api_key})

    provider = OpenAIProvider()

    with patch("app.ai.providers.openai.ChatOpenAI") as chat_model:
        with pytest.raises(AIConfigurationError) as error:
            provider.create_model(settings)

        chat_model.assert_not_called()

    assert error.value.status_code == 503

    assert error.value.code == AI_CONFIGURATION_ERROR_CODE


def test_openai_model_configuration(
    enabled_ai_settings: AISettings,
) -> None:
    """Forward validated settings to the LangChain model."""

    provider = OpenAIProvider()

    with patch(
        "app.ai.providers.openai.ChatOpenAI",
        autospec=True,
    ) as chat_model:
        model = provider.create_model(enabled_ai_settings)

        chat_model.assert_called_once_with(
            model=enabled_ai_settings.model_name,
            api_key=enabled_ai_settings.api_key,
            timeout=enabled_ai_settings.timeout_seconds,
            max_tokens=enabled_ai_settings.max_output_tokens,
            max_retries=enabled_ai_settings.max_retries,
            use_responses_api=True,
            store=False,
        )

        assert model is chat_model.return_value


def test_factory_with_injected_settings(
    enabled_ai_settings: AISettings,
) -> None:
    """Use supplied settings instead of cached configuration."""

    with (
        patch("app.ai.factory.get_ai_settings") as get_settings,
        patch("app.ai.providers.openai.ChatOpenAI") as chat_model,
    ):
        model = create_chat_model(enabled_ai_settings)

        get_settings.assert_not_called()
        chat_model.assert_called_once()

        assert model is chat_model.return_value


def test_factory_loads_default_settings(
    enabled_ai_settings: AISettings,
) -> None:
    """Load cached settings when none are supplied."""

    with (
        patch(
            "app.ai.factory.get_ai_settings",
            return_value=enabled_ai_settings,
        ) as get_settings,
        patch("app.ai.providers.openai.ChatOpenAI") as chat_model,
    ):
        model = create_chat_model()

        get_settings.assert_called_once_with()
        chat_model.assert_called_once()

        assert model is chat_model.return_value


def test_real_chat_model_construction(
    enabled_ai_settings: AISettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Construct a real wrapper without submitting an API request."""

    monkeypatch.delenv("OPENAI_API_BASE", raising=False)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("OPENAI_PROXY", raising=False)

    model = create_chat_model(enabled_ai_settings)

    assert isinstance(model, BaseChatModel)

    assert model.model_name == enabled_ai_settings.model_name
    assert model.max_tokens == enabled_ai_settings.max_output_tokens
    assert model.max_retries == enabled_ai_settings.max_retries
    assert model.request_timeout == enabled_ai_settings.timeout_seconds
    assert model.use_responses_api is True
    assert model.store is False
