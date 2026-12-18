import asyncio
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from sqlalchemy import delete, func, select, text, update

from app.ai.conversations.distributed_rate_limit import (
    PostgresAIGenerationLimiter,
)
from app.ai.conversations.rate_limit_models import AIGenerationState
from app.db.config import DatabaseSettings
from app.db.engine import build_database_engine
from app.db.session import build_session_factory
from app.modules.users.models import User
from app.shared.constants import (
    AI_GENERATION_BUSY_RETRY_SECONDS,
    AI_GENERATION_MAX_REQUESTS,
    AI_GENERATION_WINDOW_SECONDS,
)

pytestmark = pytest.mark.integration


def test_distributed_ai_generation_rate_limit(
    integration_settings: DatabaseSettings,
) -> None:
    """Verify distributed AI generation limits using PostgreSQL."""

    assert (
        integration_settings.host,
        integration_settings.port,
        integration_settings.db,
        integration_settings.user,
    ) == ("127.0.0.1", 5434, "engops_test", "engops_test")

    async def verify_database() -> None:
        engine = build_database_engine(integration_settings)

        try:
            async with engine.connect() as connection:
                result = await connection.execute(
                    text("SELECT current_database(), current_user")
                )

                assert tuple(result.one()) == (
                    "engops_test",
                    "engops_test",
                )

        finally:
            await engine.dispose()

    asyncio.run(
        verify_database(),
        loop_factory=asyncio.SelectorEventLoop,
    )

    config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))

    config.attributes["configure_logging"] = False
    config.attributes["database_settings"] = integration_settings

    command.upgrade(config, "head")

    async def workflow() -> None:
        engine = build_database_engine(integration_settings)

        user_id, other_id = uuid4(), uuid4()

        try:
            factory = build_session_factory(engine)

            first = PostgresAIGenerationLimiter(factory)

            second = PostgresAIGenerationLimiter(
                build_session_factory(engine),
            )

            async with factory.begin() as session:
                session.add_all(
                    [
                        User(
                            id=user_id,
                            email=f"limiter-{user_id}@example.com",
                        ),
                        User(
                            id=other_id,
                            email=f"limiter-{other_id}@example.com",
                        ),
                    ]
                )

            try:
                # 1. Verify concurrent request protection.

                release = asyncio.Event()

                async def compete(
                    limiter: PostgresAIGenerationLimiter,
                ) -> int:
                    try:
                        async with limiter.acquire(user_id):
                            await release.wait()

                        return 201

                    except HTTPException as exc:
                        release.set()

                        assert exc.headers is not None

                        assert exc.headers["Retry-After"] == str(
                            AI_GENERATION_BUSY_RETRY_SECONDS,
                        )

                        return exc.status_code

                results = await asyncio.wait_for(
                    asyncio.gather(
                        compete(first),
                        compete(second),
                    ),
                    timeout=15,
                )

                assert sorted(results) == [201, 429]

                # 2. Verify independent users and failed attempts.

                with pytest.raises(
                    RuntimeError,
                    match="Simulated failure",
                ):
                    async with (
                        first.acquire(user_id),
                        second.acquire(other_id),
                    ):
                        raise RuntimeError(
                            "Simulated failure",
                        )

                # 3. Verify the shared request quota.

                for index in range(
                    AI_GENERATION_MAX_REQUESTS - 2,
                ):
                    limiter = first if index % 2 == 0 else second

                    async with limiter.acquire(user_id):
                        pass

                with pytest.raises(HTTPException) as error:
                    async with second.acquire(user_id):
                        pass

                assert error.value.status_code == 429
                assert error.value.headers is not None

                assert (
                    1
                    <= int(error.value.headers["Retry-After"])
                    <= AI_GENERATION_WINDOW_SECONDS
                )

                # 4. Simulate an expired request window.

                async with factory.begin() as session:
                    now = await session.scalar(
                        select(func.clock_timestamp()),
                    )

                    assert isinstance(now, datetime)

                    expired_at = now - timedelta(
                        seconds=AI_GENERATION_WINDOW_SECONDS + 1,
                    )

                    await session.execute(
                        update(AIGenerationState)
                        .where(
                            AIGenerationState.user_id == user_id,
                        )
                        .values(
                            attempts=[expired_at] * AI_GENERATION_MAX_REQUESTS,
                        )
                    )

                # 5. Verify expired lease recovery and
                # protection against outdated releases.

                entered = asyncio.Event()
                finish_old = asyncio.Event()

                async def old_request() -> None:
                    async with first.acquire(user_id):
                        entered.set()
                        await finish_old.wait()

                async with asyncio.TaskGroup() as group:
                    old_task = group.create_task(old_request())

                    try:
                        await asyncio.wait_for(
                            entered.wait(),
                            timeout=15,
                        )

                        async with factory.begin() as session:
                            await session.execute(
                                update(AIGenerationState)
                                .where(
                                    AIGenerationState.user_id == user_id,
                                )
                                .values(
                                    lease_expires_at=expired_at,
                                )
                            )

                        async with second.acquire(user_id):
                            finish_old.set()

                            await old_task

                            with pytest.raises(
                                HTTPException,
                            ) as busy:
                                async with first.acquire(user_id):
                                    pass

                            assert busy.value.status_code == 429

                    finally:
                        finish_old.set()

                # Verify that normal release permits more requests.

                async with first.acquire(user_id):
                    pass

            finally:
                # Remove only the users created by this test.

                async with factory.begin() as session:
                    await session.execute(
                        delete(User).where(
                            User.id.in_([user_id, other_id]),
                        )
                    )

        finally:
            await engine.dispose()

    asyncio.run(
        workflow(),
        loop_factory=asyncio.SelectorEventLoop,
    )
