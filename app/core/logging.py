import json
import logging
from datetime import UTC, datetime
from typing import TextIO

from app.core.config import Settings
from app.core.request_context import get_request_id

LOGGER_NAME = "engops"
HANDLER_NAME = "engops-json-handler"
SERVICE_NAME = "engineering-operations-copilot"

ALLOWED_CONTEXT_FIELDS = (
    "method",
    "path",
    "status_code",
    "duration_ms",
    "error_type",
    "ai_outcome",
    "ai_model_name",
    "ai_prompt_version",
    "ai_input_tokens",
    "ai_output_tokens",
)


class JSONFormatter(logging.Formatter):
    """Convert application log records into structured JSON."""

    def __init__(self, environment: str) -> None:
        super().__init__()
        self.environment = environment

    def format(self, record: logging.LogRecord) -> str:
        """Format a log record with approved contextual information."""

        payload: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(
                record.created,
                tz=UTC,
            ).isoformat(),
            "level": record.levelname,
            "service": SERVICE_NAME,
            "environment": self.environment,
            "logger": record.name,
            "event": record.getMessage(),
        }

        request_id = getattr(record, "request_id", None) or get_request_id()

        if request_id is not None:
            payload["request_id"] = request_id

        for field in ALLOWED_CONTEXT_FIELDS:
            value = getattr(record, field, None)

            if value is not None:
                payload[field] = value

        return json.dumps(
            payload,
            ensure_ascii=False,
        )


def configure_logging(
    settings: Settings,
    *,
    logger: logging.Logger | None = None,
    stream: TextIO | None = None,
) -> logging.Logger:
    """Configure the application's structured logger."""

    application_logger = (
        logger if logger is not None else logging.getLogger(LOGGER_NAME)
    )

    application_logger.setLevel(settings.log_level)
    application_logger.propagate = False

    for handler in list(application_logger.handlers):
        if handler.get_name() == HANDLER_NAME:
            application_logger.removeHandler(handler)
            handler.close()

    handler = logging.StreamHandler(stream)
    handler.set_name(HANDLER_NAME)
    handler.setLevel(settings.log_level)

    handler.setFormatter(
        JSONFormatter(
            environment=settings.app_env,
        )
    )

    application_logger.addHandler(handler)

    return application_logger


def get_logger(
    name: str | None = None,
) -> logging.Logger:
    """Return the application logger or a named child logger."""

    logger_name = f"{LOGGER_NAME}.{name}" if name else LOGGER_NAME

    return logging.getLogger(logger_name)
