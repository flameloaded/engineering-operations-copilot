from functools import lru_cache
from typing import Literal, Self

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration for the Engineering Operations Copilot."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="ENGOPS_",
        case_sensitive=False,
        extra="forbid",
        frozen=True,
    )

    # Application configuration
    app_name: str = "AI Engineering Operations Copilot"

    app_env: Literal[
        "development",
        "testing",
        "staging",
        "production",
    ] = "development"

    debug: bool = False

    # Logging configuration
    log_level: Literal[
        "DEBUG",
        "INFO",
        "WARNING",
        "ERROR",
        "CRITICAL",
    ] = "INFO"

    @property
    def is_production(self) -> bool:
        """Determine whether the application runs in production."""
        return self.app_env == "production"

    @model_validator(mode="after")
    def validate_environment(self) -> Self:
        """Prevent unsafe production configurations."""

        if self.is_production and self.debug:
            raise ValueError("Debug mode must be disabled in production.")

        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached application settings instance."""

    return Settings()
