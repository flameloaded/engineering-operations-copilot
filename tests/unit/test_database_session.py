import asyncio
from collections.abc import Iterator
from unittest.mock import MagicMock, Mock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
)

from app.core.config import Settings
from app.db.config import DatabaseSettings
from app.db.engine import build_database_engine
from app.db.session import (
    DatabaseSession,
    build_session_factory,
)
from app.main import create_app


@pytest.fixture
def database_settings() -> DatabaseSettings:
    """Provide deterministic database settings."""

    return DatabaseSettings(
        _env_file=None,
        host="127.0.0.1",
        port=5433,
        db="engops_test",
        user="test_user",
        password=SecretStr("synthetic-test-password"),
        pool_size=5,
        max_overflow=10,
        pool_timeout=30,
        pool_recycle=1800,
        connect_timeout=5,
    )


@pytest.fixture
def session_factory(
    database_settings: DatabaseSettings,
) -> Iterator[async_sessionmaker[AsyncSession]]:
    """Create a session factory without opening database connections."""

    engine = build_database_engine(database_settings)

    try:
        yield build_session_factory(engine)

    finally:
        asyncio.run(engine.dispose())


def test_session_factory_configuration(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Verify the default session configuration."""

    async def verify() -> None:
        async with session_factory() as session:
            assert isinstance(session, AsyncSession)
            assert session.sync_session.autoflush is False

            assert session.sync_session.expire_on_commit is False

            assert session.bind is not None

    asyncio.run(verify())


def test_session_factory_creates_independent_sessions(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Verify that sessions are not shared."""

    async def verify() -> None:
        async with (
            session_factory() as first_session,
            session_factory() as second_session,
        ):
            assert first_session is not second_session

            assert first_session.bind is second_session.bind

    asyncio.run(verify())


def test_session_factory_application_lifecycle(
    testing_settings: Settings,
    database_settings: DatabaseSettings,
) -> None:
    """Verify session factory startup and shutdown."""

    application = create_app(
        testing_settings,
        database_settings=database_settings,
    )

    assert application.state.db_session_factory is None

    with TestClient(application):
        factory = application.state.db_session_factory

        assert isinstance(
            factory,
            async_sessionmaker,
        )

    assert application.state.db_session_factory is None
    assert application.state.db_engine is None


def test_session_factory_disabled_application(
    testing_settings: Settings,
) -> None:
    """Verify database-independent applications remain supported."""

    application = create_app(testing_settings)

    with TestClient(application):
        assert application.state.db_session_factory is None

    assert application.state.db_session_factory is None


def test_database_session_unavailable(
    testing_settings: Settings,
) -> None:
    """Return a service unavailable error without a session factory."""

    application = create_app(testing_settings)

    @application.get("/test-database-session")
    async def test_endpoint(
        session: DatabaseSession,
    ) -> dict[str, bool]:
        return {"available": True}

    with TestClient(application) as client:
        response = client.get("/test-database-session")

    assert response.status_code == 503


def test_database_session_dependency_cleanup(
    testing_settings: Settings,
) -> None:
    """Verify session creation and cleanup after a successful request."""

    application = create_app(testing_settings)

    mock_session = MagicMock(spec=AsyncSession)

    mock_session.__aenter__.return_value = mock_session
    mock_session.__aexit__.return_value = False

    mock_factory = Mock(
        return_value=mock_session,
    )

    @application.get("/test-database-session")
    async def test_endpoint(
        session: DatabaseSession,
    ) -> dict[str, bool]:
        return {
            "correct_session": session is mock_session,
        }

    with TestClient(application) as client:
        application.state.db_session_factory = mock_factory

        response = client.get("/test-database-session")

        assert response.status_code == 200

        assert response.json() == {
            "correct_session": True,
        }

        mock_factory.assert_called_once()

        mock_session.__aenter__.assert_awaited_once()

        mock_session.__aexit__.assert_awaited_once_with(
            None,
            None,
            None,
        )


def test_database_session_cleanup_after_exception(
    testing_settings: Settings,
) -> None:
    """Verify session cleanup even when an endpoint fails."""

    application = create_app(testing_settings)

    mock_session = MagicMock(spec=AsyncSession)

    mock_session.__aenter__.return_value = mock_session
    mock_session.__aexit__.return_value = False

    mock_factory = Mock(
        return_value=mock_session,
    )

    @application.get("/test-database-error")
    async def test_endpoint(
        session: DatabaseSession,
    ) -> None:
        raise HTTPException(
            status_code=409,
            detail="Simulated database operation failure",
        )

    with TestClient(application) as client:
        application.state.db_session_factory = mock_factory

        response = client.get("/test-database-error")

        assert response.status_code == 409

        mock_session.__aenter__.assert_awaited_once()
        mock_session.__aexit__.assert_awaited_once()

        exit_arguments = mock_session.__aexit__.await_args.args

        assert exit_arguments[0] is HTTPException
