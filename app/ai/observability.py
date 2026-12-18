import asyncio
import logging
import sys
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
from time import perf_counter

from langchain_core.messages import AIMessage

from app.core.logging import get_logger
from app.shared.constants import AI_TOKEN_COUNT_MAX

logger = get_logger("ai.observability")


class AIObservationEvent(StrEnum):
    """Identify the monitored AI operation."""

    PROJECT_ANALYSIS = "ai_project_analysis"
    CONVERSATION_ANALYSIS = "ai_conversation_analysis"
    MODEL_GENERATION = "ai_model_generation"


def valid_token_count(value: object) -> int | None:
    """Accept only valid provider-reported token counts."""

    if (
        isinstance(value, int)
        and not isinstance(value, bool)
        and 0 <= value <= AI_TOKEN_COUNT_MAX
    ):
        return value

    return None


@dataclass(slots=True)
class AIUsageObservation:
    """Maintain usage metadata for one model execution."""

    input_tokens: int | None = None
    output_tokens: int | None = None

    def capture_usage(self, raw_message: object) -> None:
        """Extract validated token usage from a provider response."""

        if not isinstance(raw_message, AIMessage):
            return

        usage = raw_message.usage_metadata

        if not isinstance(usage, Mapping):
            return

        self.input_tokens = valid_token_count(
            usage.get("input_tokens"),
        )

        self.output_tokens = valid_token_count(
            usage.get("output_tokens"),
        )


@contextmanager
def observe_ai_operation(
    event: AIObservationEvent,
    *,
    model_name: str | None = None,
    prompt_version: str | None = None,
) -> Iterator[AIUsageObservation]:
    """Record operational metrics without exposing conversation content."""

    started = perf_counter()

    observation = AIUsageObservation()

    completed = False

    try:
        yield observation

        completed = True

    finally:
        error = None if completed else sys.exc_info()[0]

        if completed:
            outcome = "success"

        elif error is not None and issubclass(
            error,
            asyncio.CancelledError,
        ):
            outcome = "cancelled"

        else:
            outcome = "failed"

        logger.log(
            logging.INFO if completed else logging.WARNING,
            event.value,
            extra={
                "ai_outcome": outcome,
                "ai_model_name": model_name,
                "ai_prompt_version": prompt_version,
                "ai_input_tokens": observation.input_tokens,
                "ai_output_tokens": observation.output_tokens,
                "duration_ms": round(
                    (perf_counter() - started) * 1000,
                    2,
                ),
                "error_type": (error.__name__ if error is not None else None),
            },
        )
