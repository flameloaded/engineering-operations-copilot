from app.core.exceptions import AppError, ServiceUnavailableError
from app.shared.constants import (
    AI_CONFIGURATION_ERROR_CODE,
    AI_CONVERSATION_CAPACITY_ERROR_CODE,
    AI_CONVERSATION_CONFLICT_ERROR_CODE,
    AI_DISABLED_ERROR_CODE,
    AI_EXECUTION_ERROR_CODE,
    AI_INVALID_EVIDENCE_ERROR_CODE,
    AI_INVALID_RESPONSE_ERROR_CODE,
    AI_PROVIDER_UNSUPPORTED_ERROR_CODE,
)


class AIDisabledError(ServiceUnavailableError):
    """Raised when AI functionality is disabled."""

    def __init__(self) -> None:
        super().__init__(
            message="AI functionality is currently disabled.",
            code=AI_DISABLED_ERROR_CODE,
        )


class UnsupportedAIProviderError(ServiceUnavailableError):
    """Raised when a configured AI provider is unsupported."""

    def __init__(self) -> None:
        super().__init__(
            message="The configured AI provider is not supported.",
            code=AI_PROVIDER_UNSUPPORTED_ERROR_CODE,
        )


class AIConfigurationError(ServiceUnavailableError):
    """Raised when AI configuration is incomplete."""

    def __init__(self) -> None:
        super().__init__(
            message="The AI subsystem is not correctly configured.",
            code=AI_CONFIGURATION_ERROR_CODE,
        )


class AIExecutionError(ServiceUnavailableError):
    """Raised when the AI provider cannot complete a request."""

    def __init__(self) -> None:
        super().__init__(
            message="The AI request could not be completed.",
            code=AI_EXECUTION_ERROR_CODE,
        )


class AIResponseValidationError(AppError):
    """Raised when the model produces an invalid response."""

    def __init__(self) -> None:
        super().__init__(
            message="The AI provider returned an invalid response.",
            code=AI_INVALID_RESPONSE_ERROR_CODE,
            status_code=502,
        )


class AIInvalidEvidenceError(AppError):
    """Raised when an AI response references unknown evidence."""

    def __init__(self) -> None:
        super().__init__(
            message="The AI response contains unsupported evidence.",
            code=AI_INVALID_EVIDENCE_ERROR_CODE,
            status_code=502,
        )


class AIConversationConflictError(AppError):
    """Raised when a conversation changes during processing."""

    def __init__(self) -> None:
        super().__init__(
            message="The conversation has changed. Please retry your request.",
            code=AI_CONVERSATION_CONFLICT_ERROR_CODE,
            status_code=409,
        )


class AIConversationCapacityError(ServiceUnavailableError):
    """Raised when the conversation store reaches its capacity."""

    def __init__(self) -> None:
        super().__init__(
            message="The conversation store has reached its capacity.",
            code=AI_CONVERSATION_CAPACITY_ERROR_CODE,
        )
