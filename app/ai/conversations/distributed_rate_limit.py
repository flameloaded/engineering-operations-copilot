import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from math import ceil
from uuid import UUID, uuid4

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.ai.conversations.rate_limit_errors import (
    generation_busy_error,
    generation_quota_error,
)
from app.ai.conversations.rate_limit_models import AIGenerationState
from app.core.exceptions import ServiceUnavailableError, UnauthorizedError
from app.core.logging import get_logger
from app.shared.constants import (
    AI_GENERATION_DEADLINE_SECONDS,
    AI_GENERATION_LEASE_SECONDS,
    AI_GENERATION_MAX_REQUESTS,
    AI_GENERATION_WINDOW_SECONDS,
)

logger = get_logger("ai.rate_limit")


class PostgresAIGenerationLimiter:
    """Coordinate AI generation limits across application instances."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self._session_factory = session_factory

    async def _reserve(
        self,
        user_id: UUID,
    ) -> UUID:
        """Atomically reserve a generation attempt."""

        lease_id = uuid4()

        async with self._session_factory.begin() as session:
            insert_statement = (
                insert(AIGenerationState)
                .values(user_id=user_id)
                .on_conflict_do_nothing(
                    index_elements=[AIGenerationState.user_id],
                )
            )

            await session.execute(insert_statement)

            statement = (
                select(AIGenerationState)
                .where(AIGenerationState.user_id == user_id)
                .with_for_update()
            )

            state = await session.scalar(statement)

            if state is None:
                raise UnauthorizedError()

            now = await session.scalar(
                select(func.clock_timestamp()),
            )

            if not isinstance(now, datetime):
                raise ServiceUnavailableError(
                    "Generation limiter clock is unavailable.",
                )

            cutoff = now - timedelta(
                seconds=AI_GENERATION_WINDOW_SECONDS,
            )

            attempts = [attempt for attempt in state.attempts if attempt > cutoff]

            if state.lease_expires_at is not None and state.lease_expires_at > now:
                raise generation_busy_error()

            if len(attempts) >= AI_GENERATION_MAX_REQUESTS:
                reset_at = min(attempts) + timedelta(
                    seconds=AI_GENERATION_WINDOW_SECONDS,
                )

                retry_after = max(
                    1,
                    ceil((reset_at - now).total_seconds()),
                )

                raise generation_quota_error(retry_after)

            state.attempts = [
                *attempts,
                now,
            ]

            state.lease_id = lease_id

            state.lease_expires_at = now + timedelta(
                seconds=AI_GENERATION_LEASE_SECONDS,
            )

        return lease_id

    async def _release(
        self,
        user_id: UUID,
        lease_id: UUID,
    ) -> None:
        """Release only the reservation owned by this request."""

        async with self._session_factory.begin() as session:
            statement = (
                update(AIGenerationState)
                .where(
                    AIGenerationState.user_id == user_id,
                    AIGenerationState.lease_id == lease_id,
                )
                .values(
                    lease_id=None,
                    lease_expires_at=None,
                )
            )

            await session.execute(statement)

    @asynccontextmanager
    async def acquire(
        self,
        user_id: UUID,
    ) -> AsyncIterator[None]:
        """Reserve and release a distributed generation lease."""

        try:
            lease_id = await self._reserve(user_id)

        except SQLAlchemyError as exc:
            raise ServiceUnavailableError(
                "AI generation rate limiter is unavailable.",
            ) from exc

        try:
            async with asyncio.timeout(
                AI_GENERATION_DEADLINE_SECONDS,
            ):
                yield

        except TimeoutError as exc:
            raise ServiceUnavailableError(
                "AI generation exceeded its processing deadline.",
            ) from exc

        finally:
            try:
                await self._release(
                    user_id,
                    lease_id,
                )

            except SQLAlchemyError as exc:
                logger.warning(
                    "ai_generation_lease_release_failed error_type=%s",
                    type(exc).__name__,
                )
