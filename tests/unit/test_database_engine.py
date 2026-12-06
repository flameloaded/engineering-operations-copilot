import asyncio
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.pool import AsyncAdaptedQueuePool

from app.core.config import Settings
from app.db.config import DatabaseSettings
from app.db.engine import build_database_engine
from app.main import create_app


@pytest.fixture
def database_settings() -> DatabaseSettings:
    """Provide isolated database configuration for unit tests."""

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


def test_database_engine_configuration(
    database_settings: DatabaseSettings,
) -> None:
    """Verify asynchronous engine and connection pool configuration."""

    engine = build_database_engine(database_settings)

    try:
        assert isinstance(engine, AsyncEngine)
        assert engine.dialect.is_async
        assert engine.url == database_settings.database_url

        assert isinstance(
            engine.pool,
            AsyncAdaptedQueuePool,
        )

        assert engine.pool.size() == 5
        assert engine.pool.timeout() == 30
        assert engine.sync_engine.hide_parameters is True
        assert engine.echo is False

    finally:
        asyncio.run(engine.dispose())


def test_custom_pool_configuration(
    database_settings: DatabaseSettings,
) -> None:
    """Verify that custom connection pool settings are respected."""

    settings = database_settings.model_copy(
        update={
            "pool_size": 3,
            "max_overflow": 2,
            "pool_timeout": 15,
        }
    )

    engine = build_database_engine(settings)

    try:
        assert isinstance(
            engine.pool,
            AsyncAdaptedQueuePool,
        )

        assert engine.pool.size() == 3
        assert engine.pool.timeout() == 15

    finally:
        asyncio.run(engine.dispose())


def test_engine_factory_passes_connection_options(
    database_settings: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify that engine configuration is forwarded correctly."""

    mock_factory = Mock(
        return_value=Mock(spec=AsyncEngine),
    )

    monkeypatch.setattr(
        "app.db.engine.create_async_engine",
        mock_factory,
    )

    build_database_engine(database_settings)

    mock_factory.assert_called_once_with(
        url=database_settings.database_url,
        echo=False,
        hide_parameters=True,
        pool_size=5,
        max_overflow=10,
        pool_timeout=30,
        pool_recycle=1800,
        pool_pre_ping=True,
        connect_args={
            "connect_timeout": 5,
        },
    )


def test_database_disabled_application(
    testing_settings: Settings,
) -> None:
    """Verify that database-independent applications still work."""

    application = create_app(testing_settings)

    with TestClient(application) as client:
        assert application.state.db_engine is None

        response = client.get("/health")

        assert response.status_code == 200

    assert application.state.db_engine is None


def test_database_engine_lifecycle(
    testing_settings: Settings,
    database_settings: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify engine creation and disposal during application lifecycle."""

    mock_engine = Mock(spec=AsyncEngine)
    mock_engine.dispose = AsyncMock()

    mock_factory = Mock(
        return_value=mock_engine,
    )

    monkeypatch.setattr(
        "app.main.build_database_engine",
        mock_factory,
    )

    application = create_app(
        testing_settings,
        database_settings=database_settings,
    )

    assert application.state.db_engine is None

    with TestClient(application) as client:
        assert application.state.db_engine is mock_engine

        response = client.get("/health")

        assert response.status_code == 200

    mock_factory.assert_called_once_with(
        database_settings,
    )

    mock_engine.dispose.assert_awaited_once()

    assert application.state.db_engine is None


def test_database_settings_loaded_during_startup(
    testing_settings: Settings,
    database_settings: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify that database settings are loaded during startup."""

    mock_settings = Mock(
        return_value=database_settings,
    )

    monkeypatch.setattr(
        "app.main.DatabaseSettings",
        mock_settings,
    )

    mock_engine = Mock(spec=AsyncEngine)
    mock_engine.dispose = AsyncMock()

    mock_factory = Mock(
        return_value=mock_engine,
    )

    monkeypatch.setattr(
        "app.main.build_database_engine",
        mock_factory,
    )

    application = create_app(
        testing_settings,
        enable_database=True,
    )

    mock_settings.assert_not_called()

    with TestClient(application):
        mock_settings.assert_called_once_with()

        assert application.state.db_engine is mock_engine

    mock_engine.dispose.assert_awaited_once()

    assert application.state.db_engine is None
