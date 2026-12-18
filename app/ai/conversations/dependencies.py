from typing import Annotated

from fastapi import Depends

from app.ai.conversations.distributed_rate_limit import (
    PostgresAIGenerationLimiter,
)
from app.ai.conversations.repository import (
    PostgresConversationStore,
)
from app.ai.service import EngineeringCopilotService
from app.db.session import (
    DatabaseSession,
    DatabaseSessionFactory,
)


def get_conversation_store(
    session_factory: DatabaseSessionFactory,
) -> PostgresConversationStore:
    """Provide the persistent conversation repository."""

    return PostgresConversationStore(
        session_factory=session_factory,
    )


def get_copilot_service(
    session: DatabaseSession,
    session_factory: DatabaseSessionFactory,
) -> EngineeringCopilotService:
    """Provide the engineering Copilot service."""

    return EngineeringCopilotService(
        session=session,
        context_session_factory=session_factory,
    )


def get_generation_limiter(
    session_factory: DatabaseSessionFactory,
) -> PostgresAIGenerationLimiter:
    """Provide the shared PostgreSQL-backed generation limiter."""

    return PostgresAIGenerationLimiter(
        session_factory=session_factory,
    )


ConversationStoreDependency = Annotated[
    PostgresConversationStore,
    Depends(get_conversation_store),
]


CopilotServiceDependency = Annotated[
    EngineeringCopilotService,
    Depends(get_copilot_service),
]


GenerationLimiterDependency = Annotated[
    PostgresAIGenerationLimiter,
    Depends(get_generation_limiter),
]
