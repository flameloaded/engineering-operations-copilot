import asyncio

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.ai.conversations.repository import PostgresConversationStore
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.db.config import DatabaseSettings
from app.db.engine import build_database_engine
from app.db.session import build_session_factory
from app.shared.constants import (
    AI_CONVERSATION_PURGE_BATCH_SIZE,
    AI_CONVERSATION_PURGE_MAX_BATCHES,
)

logger = get_logger("ai.retention")


async def purge_expired_conversations(
    store: PostgresConversationStore,
) -> int:
    """Remove expired conversations in bounded batches."""

    total_deleted = 0

    for _ in range(AI_CONVERSATION_PURGE_MAX_BATCHES):
        deleted = await store.purge_expired()

        total_deleted += deleted

        if deleted < AI_CONVERSATION_PURGE_BATCH_SIZE:
            break

    return total_deleted


async def run_retention_cleanup(
    database_settings: DatabaseSettings,
) -> int:
    """Execute conversation cleanup using an independent database engine."""

    engine = build_database_engine(database_settings)

    try:
        session_factory = build_session_factory(engine)

        store = PostgresConversationStore(session_factory)

        total_deleted = await purge_expired_conversations(store)

        logger.info(
            "ai_conversation_retention_completed deleted=%d",
            total_deleted,
        )

        return total_deleted

    finally:
        await engine.dispose()


def main() -> None:
    """Run conversation retention cleanup as a maintenance command."""

    configure_logging(get_settings())

    try:
        asyncio.run(
            run_retention_cleanup(DatabaseSettings()),
            loop_factory=asyncio.SelectorEventLoop,
        )

    except (ValidationError, SQLAlchemyError) as exc:
        logger.error(
            "ai_conversation_retention_failed error_type=%s",
            type(exc).__name__,
        )

        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
