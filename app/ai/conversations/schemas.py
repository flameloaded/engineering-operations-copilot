from dataclasses import dataclass
from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import Field, StringConstraints

from app.ai.conversations.enums import MessageRole
from app.ai.conversations.store import ConversationHistory
from app.ai.schemas import AISchema, EngineeringAIResponse
from app.modules.permissions.policy import Principal
from app.shared.constants import (
    AI_CONVERSATION_SEARCH_MAX_LENGTH,
    AI_MESSAGE_MODEL_NAME_MAX_LENGTH,
    AI_MESSAGE_PROMPT_VERSION_MAX_LENGTH,
    AI_TOKEN_COUNT_MAX,
    TITLE_MAX_LENGTH,
)

ConversationTitle = Annotated[
    str,
    StringConstraints(
        strict=True,
        strip_whitespace=True,
        min_length=1,
        max_length=TITLE_MAX_LENGTH,
    ),
]


class ConversationRename(AISchema):
    """Validate conversation title updates."""

    title: ConversationTitle


class AssistantMessageMetadata(AISchema):
    """Represent trusted server-generated AI metadata."""

    model_name: Annotated[
        str,
        StringConstraints(
            strict=True,
            strip_whitespace=True,
            min_length=1,
            max_length=AI_MESSAGE_MODEL_NAME_MAX_LENGTH,
        ),
    ]

    prompt_version: Annotated[
        str,
        StringConstraints(
            strict=True,
            strip_whitespace=True,
            min_length=1,
            max_length=AI_MESSAGE_PROMPT_VERSION_MAX_LENGTH,
        ),
    ]

    input_tokens: int | None = Field(
        default=None,
        ge=0,
        strict=True,
        le=AI_TOKEN_COUNT_MAX,
    )

    output_tokens: int | None = Field(
        default=None,
        ge=0,
        strict=True,
        le=AI_TOKEN_COUNT_MAX,
    )


class ConversationSummary(AISchema):
    """Represent conversation metadata."""

    id: UUID
    project_id: UUID
    title: str
    revision: int
    created_at: datetime
    updated_at: datetime


class ConversationMessage(AISchema):
    """Represent an authorised historical message."""

    id: UUID
    conversation_id: UUID
    role: MessageRole
    content: str
    sequence_number: int
    structured_response: EngineeringAIResponse | None
    model_name: str | None
    prompt_version: str | None
    input_tokens: int | None
    output_tokens: int | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class PreparedConversationTurn:
    """Internal, server-created conversation state."""

    history: ConversationHistory
    principal: Principal
    requires_github_access: bool


class ConversationSearchRequest(AISchema):
    """Validate a historical message search request."""

    query: Annotated[
        str,
        StringConstraints(
            strict=True,
            strip_whitespace=True,
            min_length=1,
            max_length=AI_CONVERSATION_SEARCH_MAX_LENGTH,
        ),
    ]


class ConversationPage(AISchema):
    """Represent a bounded page of conversations."""

    items: list[ConversationSummary]
    offset: int
    limit: int
    next_offset: int | None


class ConversationMessagePage(AISchema):
    """Represent a bounded page of conversation messages."""

    items: list[ConversationMessage]
    after_sequence: int
    limit: int
    next_after_sequence: int | None
