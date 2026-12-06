import asyncio
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.db.health import check_database_connection
from app.main import create_app


@pytest.fixture
def mock_engine() -> MagicMock:
    """Provide a simulated database engine."""

    engine = MagicMock(spec=AsyncEngine)

    connection = MagicMock()

    result = Mock()
    result.scalar_one.return_value = 1

    connection.execute = AsyncMock(
        return_value=result,
    )

    engine.connect.return_value.__aenter__.return_value = connection

    engine.connect.return_value.__aexit__.return_value = False

    return engine


def test_database_connection_available(
    mock_engine: MagicMock,
) -> None:
    """Verify successful database connectivity."""

    available = asyncio.run(check_database_connection(mock_engine))

    assert available is True

    mock_engine.connect.assert_called_once()

    context_manager = mock_engine.connect.return_value

    context_manager.__aexit__.assert_awaited_once()

    connection = context_manager.__aenter__.return_value

    connection.execute.assert_awaited_once()

    statement = connection.execute.await_args.args[0]

    assert str(statement) == "SELECT 1"


def test_database_unexpected_result(
    mock_engine: MagicMock,
) -> None:
    """Reject an unexpected database query result."""

    connection = mock_engine.connect.return_value.__aenter__.return_value

    connection.execute.return_value.scalar_one.return_value = 0

    available = asyncio.run(check_database_connection(mock_engine))

    assert available is False


def test_database_connection_failure(
    mock_engine: MagicMock,
) -> None:
    """Return False when the database connection fails."""

    mock_engine.connect.return_value.__aenter__.side_effect = SQLAlchemyError(
        "Simulated connection failure"
    )

    available = asyncio.run(check_database_connection(mock_engine))

    assert available is False


def test_database_connection_timeout(
    mock_engine: MagicMock,
) -> None:
    """Return False when a query exceeds its deadline."""

    async def slow_query(*args: object) -> None:
        await asyncio.sleep(0)

    connection = mock_engine.connect.return_value.__aenter__.return_value

    connection.execute.side_effect = slow_query

    available = asyncio.run(
        check_database_connection(
            mock_engine,
            timeout_seconds=0,
        )
    )

    assert available is False

    mock_engine.connect.return_value.__aexit__.assert_awaited_once()


def test_readiness_without_database(
    testing_settings: Settings,
) -> None:
    """Return HTTP 503 when the database engine is missing."""

    application = create_app(testing_settings)

    with TestClient(application) as client:
        response = client.get("/ready")

    assert response.status_code == 503

    assert response.json()["error"]["code"] == "SERVICE_UNAVAILABLE"


def test_readiness_with_available_database(
    testing_settings: Settings,
    mock_engine: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Return HTTP 200 when PostgreSQL is available."""

    application = create_app(testing_settings)

    mock_checker = AsyncMock(return_value=True)

    monkeypatch.setattr(
        "app.api.routes.readiness.check_database_connection",
        mock_checker,
    )

    with TestClient(application) as client:
        application.state.db_engine = mock_engine

        response = client.get("/ready")

    assert response.status_code == 200

    assert response.json() == {
        "status": "ready",
        "database": "available",
    }

    mock_checker.assert_awaited_once_with(mock_engine)


def test_readiness_with_unavailable_database(
    testing_settings: Settings,
    mock_engine: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Return HTTP 503 when PostgreSQL is unavailable."""

    application = create_app(testing_settings)

    mock_checker = AsyncMock(return_value=False)

    monkeypatch.setattr(
        "app.api.routes.readiness.check_database_connection",
        mock_checker,
    )

    with TestClient(application) as client:
        application.state.db_engine = mock_engine

        response = client.get("/ready")

    assert response.status_code == 503

    assert response.json()["error"]["code"] == "SERVICE_UNAVAILABLE"


def test_liveness_is_independent_of_readiness(
    testing_settings: Settings,
) -> None:
    """Verify that liveness does not depend on PostgreSQL."""

    application = create_app(testing_settings)

    with TestClient(application) as client:
        liveness = client.get("/health")
        readiness = client.get("/ready")

    assert liveness.status_code == 200
    assert readiness.status_code == 503
