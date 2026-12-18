import asyncio
from unittest.mock import AsyncMock, MagicMock, Mock
from uuid import uuid4

import pytest
from fastapi import FastAPI, Request
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
)

from app.ai.conversations import dependencies
from app.ai.conversations.repository import (
    PostgresConversationStore,
)
from app.ai.service import EngineeringCopilotService
from app.core.exceptions import ServiceUnavailableError
from app.db.session import (
    get_database_session,
    get_database_session_factory,
)
from app.modules.auth import dependencies as auth_dependencies
from app.modules.auth.dependencies import Identity
from app.modules.auth.security import digest_token
from app.modules.auth.session_binding import SessionBoundPrincipal
from app.modules.permissions.policy import Principal


def test_returns_configured_session_factory() -> None:
    """Return the existing application session factory."""

    application = FastAPI()

    session_factory = async_sessionmaker(
        class_=AsyncSession,
    )

    application.state.db_session_factory = session_factory

    request = Request(
        {
            "type": "http",
            "app": application,
        },
    )

    result = get_database_session_factory(request)

    assert result is session_factory


@pytest.mark.parametrize(
    "initialize_factory",
    [True, False],
)
def test_missing_session_factory(
    initialize_factory: bool,
) -> None:
    """Reject requests when a database factory is unavailable."""

    application = FastAPI()

    if initialize_factory:
        application.state.db_session_factory = None

    request = Request(
        {
            "type": "http",
            "app": application,
        },
    )

    with pytest.raises(ServiceUnavailableError):
        get_database_session_factory(request)


def test_database_session_creation() -> None:
    """Create a session using the configured factory."""

    application = FastAPI()

    application.state.db_session_factory = async_sessionmaker(
        class_=AsyncSession,
    )

    request = Request(
        {
            "type": "http",
            "app": application,
        },
    )

    async def run_test() -> None:
        session_generator = get_database_session(request)

        try:
            session = await anext(session_generator)

            assert isinstance(session, AsyncSession)

        finally:
            await session_generator.aclose()

    asyncio.run(run_test())


def test_conversation_store_dependency(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Inject the existing session factory into the store."""

    session_factory = async_sessionmaker(
        class_=AsyncSession,
    )

    expected_store = PostgresConversationStore(
        session_factory=session_factory,
    )

    constructor = Mock(
        return_value=expected_store,
    )

    monkeypatch.setattr(
        dependencies,
        "PostgresConversationStore",
        constructor,
    )

    result = dependencies.get_conversation_store(
        session_factory,
    )

    assert result is expected_store

    constructor.assert_called_once_with(
        session_factory=session_factory,
    )


def test_copilot_service_dependency(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Inject the database session and factory into the service."""

    session = Mock(spec=AsyncSession)

    session_factory = async_sessionmaker(
        class_=AsyncSession,
    )

    expected_service = Mock(
        spec=EngineeringCopilotService,
    )

    constructor = Mock(
        return_value=expected_service,
    )

    monkeypatch.setattr(
        dependencies,
        "EngineeringCopilotService",
        constructor,
    )

    result = dependencies.get_copilot_service(
        session=session,
        session_factory=session_factory,
    )

    assert result is expected_service

    constructor.assert_called_once_with(
        session=session,
        context_session_factory=session_factory,
    )


def test_generation_authentication_closes_transaction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Bind the principal and close the authentication transaction."""

    application = FastAPI()

    session_factory = MagicMock()

    transaction = MagicMock()

    session = Mock(spec=AsyncSession)

    transaction.__aenter__.return_value = session

    transaction.__aexit__.return_value = False

    session_factory.begin.return_value = transaction

    application.state.db_session_factory = session_factory

    principal = Principal(
        user_id=uuid4(),
        memberships=frozenset(),
        grants=frozenset(),
    )

    credentials = HTTPAuthorizationCredentials(
        scheme="Bearer",
        credentials="x" * 32,
    )

    auth_session = Mock()

    auth_session.id = uuid4()

    auth_session.access_digest = digest_token(
        credentials.credentials,
    )

    identity = Identity(
        user=Mock(),
        session=auth_session,
        principal=principal,
    )

    authenticate = AsyncMock(
        return_value=identity,
    )

    monkeypatch.setattr(
        auth_dependencies,
        "_authenticate_identity",
        authenticate,
    )

    request = Request(
        {
            "type": "http",
            "app": application,
        },
    )

    result = asyncio.run(
        auth_dependencies.get_generation_principal(
            request=request,
            credentials=credentials,
        )
    )

    assert isinstance(
        result,
        SessionBoundPrincipal,
    )

    assert result.user_id == principal.user_id

    assert result.memberships == principal.memberships

    assert result.grants == principal.grants

    assert result.auth_session_id == auth_session.id

    assert result.access_digest == auth_session.access_digest

    assert credentials.credentials not in repr(result)

    authenticate.assert_awaited_once_with(
        session=session,
        token=credentials.credentials,
    )

    transaction.__aexit__.assert_awaited_once()
