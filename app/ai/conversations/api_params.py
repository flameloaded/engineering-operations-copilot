from typing import Annotated

from fastapi import Query

from app.shared.constants import (
    AI_CONVERSATION_MAX_MESSAGES,
    AI_CONVERSATION_MAX_OFFSET,
    PAGE_SIZE,
)

ConversationOffset = Annotated[
    int,
    Query(
        ge=0,
        le=AI_CONVERSATION_MAX_OFFSET,
        description="Number of conversations to skip.",
    ),
]


ConversationLimit = Annotated[
    int,
    Query(
        ge=1,
        le=PAGE_SIZE,
        description="Maximum number of records to retrieve.",
    ),
]


MessageCursor = Annotated[
    int,
    Query(
        ge=0,
        le=AI_CONVERSATION_MAX_MESSAGES,
        description="Retrieve messages after this sequence number.",
    ),
]
