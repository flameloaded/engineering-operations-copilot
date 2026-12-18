from langchain_core.language_models.chat_models import BaseChatModel

from app.ai.config import AISettings, get_ai_settings
from app.ai.exceptions import UnsupportedAIProviderError
from app.ai.providers.base import LLMProvider
from app.ai.providers.openai import OpenAIProvider
from app.shared.constants import AI_PROVIDER_OPENAI


def get_llm_provider(
    provider_name: str,
) -> LLMProvider:
    """Return the implementation for a supported AI provider."""

    providers: dict[str, type[LLMProvider]] = {
        AI_PROVIDER_OPENAI: OpenAIProvider,
    }

    provider_class = providers.get(provider_name)

    if provider_class is None:
        raise UnsupportedAIProviderError()

    return provider_class()


def create_chat_model(
    settings: AISettings | None = None,
) -> BaseChatModel:
    """Create a chat model using the application configuration."""

    ai_settings = settings if settings is not None else get_ai_settings()

    provider = get_llm_provider(ai_settings.provider)

    return provider.create_model(ai_settings)
