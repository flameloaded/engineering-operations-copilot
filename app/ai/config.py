from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.shared.constants import (
    AI_DEFAULT_MAX_OUTPUT_TOKENS,
    AI_DEFAULT_MAX_RETRIES,
    AI_DEFAULT_MODEL,
    AI_DEFAULT_TIMEOUT_SECONDS,
    AI_PROVIDER_OPENAI,
)


class AISettings(BaseSettings):
    """Configuration for the optional AI subsystem."""

    model_config = SettingsConfigDict(
        env_file=".env.ai",
        env_file_encoding="utf-8",
        env_prefix="ENGOPS_AI_",
        case_sensitive=False,
        extra="forbid",
        frozen=True,
        str_strip_whitespace=True,
        hide_input_in_errors=True,
    )

    enabled: bool = False

    provider: Literal["openai"] = AI_PROVIDER_OPENAI

    model_name: str = Field(
        default=AI_DEFAULT_MODEL,
        min_length=1,
    )

    api_key: SecretStr | None = Field(
        default=None,
        repr=False,
    )

    timeout_seconds: int = Field(
        default=AI_DEFAULT_TIMEOUT_SECONDS,
        ge=1,
        le=120,
    )

    max_output_tokens: int = Field(
        default=AI_DEFAULT_MAX_OUTPUT_TOKENS,
        ge=256,
        le=16384,
    )

    max_retries: int = Field(
        default=AI_DEFAULT_MAX_RETRIES,
        ge=0,
        le=3,
    )

    @model_validator(mode="after")
    def validate_credentials(self) -> Self:
        """Require credentials when AI functionality is enabled."""

        if self.enabled and (
            self.api_key is None or not self.api_key.get_secret_value().strip()
        ):
            raise ValueError("AI requires a non-empty API key when enabled.")

        return self


@lru_cache(maxsize=1)
def get_ai_settings() -> AISettings:
    """Load configuration only when the AI subsystem needs it."""

    return AISettings()
