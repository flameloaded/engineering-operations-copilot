from langchain_core.language_models.chat_models import BaseChatModel
from langchain_openai import ChatOpenAI

from app.ai.config import AISettings
from app.ai.exceptions import AIConfigurationError
from app.ai.providers.base import LLMProvider


class OpenAIProvider(LLMProvider):
    """Provide OpenAI chat models through LangChain."""

    def _build_model(
        self,
        settings: AISettings,
    ) -> BaseChatModel:
        """Create an OpenAI model using validated settings."""

        api_key = settings.api_key

        if api_key is None or not api_key.get_secret_value().strip():
            raise AIConfigurationError()

        return ChatOpenAI(
            model=settings.model_name,
            api_key=api_key,
            timeout=settings.timeout_seconds,
            max_tokens=settings.max_output_tokens,
            max_retries=settings.max_retries,
            use_responses_api=True,
            store=False,
        )
