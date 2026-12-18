from abc import ABC, abstractmethod

from langchain_core.language_models.chat_models import BaseChatModel

from app.ai.config import AISettings
from app.ai.exceptions import AIDisabledError


class LLMProvider(ABC):
    """Define the common contract for LLM providers."""

    def create_model(
        self,
        settings: AISettings,
    ) -> BaseChatModel:
        """Validate AI availability and create a chat model."""

        if not settings.enabled:
            raise AIDisabledError()

        return self._build_model(settings)

    @abstractmethod
    def _build_model(
        self,
        settings: AISettings,
    ) -> BaseChatModel:
        """Build the provider-specific chat model."""
        raise NotImplementedError
