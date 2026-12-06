import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from httpx import ASGITransport, AsyncClient
from sqlalchemy import MetaData, String, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.core.config import Settings
from app.db.base import NAMING_CONVENTION
from app.db.config import DatabaseSettings
from app.db.engine import build_database_engine
from app.db.mixins import TimestampMixin, UUIDPrimaryKeyMixin
from app.db.repository import BaseRepository
from app.db.session import DatabaseSession, build_session_factory
from app.main import create_app

pytestmark = pytest.mark.integration

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class IntegrationBase(DeclarativeBase):
    """Keep test models separate from application models."""

    metadata = MetaData(
        naming_convention=NAMING_CONVENTION,
    )


class IntegrationProject(
    UUIDPrimaryKeyMixin,
    TimestampMixin,
    IntegrationBase,
):
    """Temporary model for real PostgreSQL testing."""

    __tablename__ = "integration_project_probe"

    name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        unique=True,
    )


async def verify_test_database(
    engine: AsyncEngine,
) -> None:
    """Prevent tests from operating on an unexpected database."""

    async with engine.connect() as connection:
        result = await connection.execute(
            text("SELECT current_database(), current_user")
        )

        database_name, database_user = result.one()

        assert database_name == "engops_test"
        assert database_user == "engops_test"


@asynccontextmanager
async def probe_sessions(
    settings: DatabaseSettings,
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Create isolated test tables and manage database resources."""

    engine = build_database_engine(settings)

    try:
        await verify_test_database(engine)

        async with engine.begin() as connection:
            await connection.run_sync(IntegrationBase.metadata.create_all)

        try:
            yield build_session_factory(engine)

        finally:
            async with engine.begin() as connection:
                await connection.run_sync(IntegrationBase.metadata.drop_all)

    finally:
        await engine.dispose()


def test_migration_round_trip(
    integration_settings: DatabaseSettings,
) -> None:
    """Verify real PostgreSQL migration upgrade and downgrade."""

    config = Config(str(PROJECT_ROOT / "alembic.ini"))

    config.attributes["configure_logging"] = False

    config.attributes["database_settings"] = integration_settings

    async def read_revision() -> str | None:
        engine = build_database_engine(integration_settings)

        try:
            await verify_test_database(engine)

            async with engine.connect() as connection:
                return await connection.run_sync(
                    lambda sync_connection: MigrationContext.configure(
                        sync_connection
                    ).get_current_revision()
                )

        finally:
            await engine.dispose()

    asyncio.run(
        read_revision(),
        loop_factory=asyncio.SelectorEventLoop,
    )

    command.upgrade(config, "head")

    try:
        revision = asyncio.run(
            read_revision(),
            loop_factory=asyncio.SelectorEventLoop,
        )

        assert revision == "0001"

        command.check(config)

        command.downgrade(config, "base")

        revision = asyncio.run(
            read_revision(),
            loop_factory=asyncio.SelectorEventLoop,
        )

        assert revision is None

    finally:
        command.upgrade(config, "head")

    revision = asyncio.run(
        read_revision(),
        loop_factory=asyncio.SelectorEventLoop,
    )

    assert revision == "0001"

    command.current(
        config,
        check_heads=True,
    )


def test_application_database_readiness(
    integration_settings: DatabaseSettings,
    testing_settings: Settings,
) -> None:
    """Verify FastAPI readiness and real request-scoped sessions."""

    async def verify() -> None:

        application = create_app(
            testing_settings,
            database_settings=integration_settings,
        )

        @application.get("/test-database")
        async def database_probe(
            session: DatabaseSession,
        ) -> dict[str, int]:

            result = await session.execute(text("SELECT 1"))

            return {"result": int(result.scalar_one())}

        async with application.router.lifespan_context(application):
            engine = application.state.db_engine

            await verify_test_database(engine)

            transport = ASGITransport(app=application)

            async with AsyncClient(
                transport=transport,
                base_url="http://testserver",
            ) as client:
                liveness = await client.get("/health")

                readiness = await client.get("/ready")

                database_response = await client.get("/test-database")

                assert liveness.status_code == 200

                assert readiness.status_code == 200

                assert readiness.json() == {
                    "status": "ready",
                    "database": "available",
                }

                assert database_response.status_code == 200

                assert database_response.json() == {"result": 1}

            assert engine.pool.checkedout() == 0

        assert application.state.db_engine is None

        assert application.state.db_session_factory is None

    asyncio.run(
        verify(),
        loop_factory=asyncio.SelectorEventLoop,
    )


def test_repository_crud(
    integration_settings: DatabaseSettings,
) -> None:
    """Verify actual repository CRUD operations."""

    async def verify() -> None:

        async with probe_sessions(integration_settings) as factory:
            # CREATE
            async with factory.begin() as session:
                repository = BaseRepository(
                    IntegrationProject,
                    session,
                )

                project = IntegrationProject(name="Engineering Copilot")

                await repository.create(project)

                await session.refresh(project)

                project_id = project.id

                original_created_at = project.created_at

                original_updated_at = project.updated_at

                assert isinstance(project_id, UUID)

                assert project.created_at.tzinfo is not None

                assert project.updated_at.tzinfo is not None

            # READ AND UPDATE
            async with factory.begin() as session:
                repository = BaseRepository(
                    IntegrationProject,
                    session,
                )

                project = await repository.get_by_id(project_id)

                assert project is not None

                assert project.name == "Engineering Copilot"

                project.name = "AI Engineering Copilot"

                await repository.update(project)

                await session.refresh(project)

                assert project.created_at == original_created_at

                assert project.updated_at > original_updated_at

            # VERIFY UPDATE AND DELETE
            async with factory.begin() as session:
                repository = BaseRepository(
                    IntegrationProject,
                    session,
                )

                project = await repository.get_by_id(project_id)

                assert project is not None

                assert project.name == "AI Engineering Copilot"

                await repository.delete(project)

            # VERIFY DELETION
            async with factory() as session:
                repository = BaseRepository(
                    IntegrationProject,
                    session,
                )

                project = await repository.get_by_id(project_id)

                assert project is None

    asyncio.run(
        verify(),
        loop_factory=asyncio.SelectorEventLoop,
    )


def test_repository_pagination(
    integration_settings: DatabaseSettings,
) -> None:
    """Verify pagination using real PostgreSQL records."""

    async def verify() -> None:

        async with probe_sessions(integration_settings) as factory:
            project_ids = sorted(uuid4() for _ in range(5))

            async with factory.begin() as session:
                repository = BaseRepository(
                    IntegrationProject,
                    session,
                )

                for index, project_id in enumerate(project_ids):
                    await repository.create(
                        IntegrationProject(
                            id=project_id,
                            name=f"Project {index}",
                        )
                    )

            async with factory() as session:
                repository = BaseRepository(
                    IntegrationProject,
                    session,
                )

                first_page = await repository.list_all(
                    offset=0,
                    limit=2,
                )

                second_page = await repository.list_all(
                    offset=2,
                    limit=2,
                )

                third_page = await repository.list_all(
                    offset=4,
                    limit=2,
                )

                assert [p.id for p in first_page] == (project_ids[:2])

                assert [p.id for p in second_page] == (project_ids[2:4])

                assert [p.id for p in third_page] == (project_ids[4:])

    asyncio.run(
        verify(),
        loop_factory=asyncio.SelectorEventLoop,
    )


def test_transaction_rollback(
    integration_settings: DatabaseSettings,
) -> None:
    """Verify flushed records disappear after rollback."""

    async def verify() -> None:

        async with probe_sessions(integration_settings) as factory:
            project_id = uuid4()

            with pytest.raises(
                RuntimeError,
                match="Simulated transaction failure",
            ):
                async with factory.begin() as session:
                    repository = BaseRepository(
                        IntegrationProject,
                        session,
                    )

                    await repository.create(
                        IntegrationProject(
                            id=project_id,
                            name="Rollback Project",
                        )
                    )

                    existing = await repository.get_by_id(project_id)

                    assert existing is not None

                    raise RuntimeError("Simulated transaction failure")

            async with factory() as session:
                repository = BaseRepository(
                    IntegrationProject,
                    session,
                )

                existing = await repository.get_by_id(project_id)

                assert existing is None

    asyncio.run(
        verify(),
        loop_factory=asyncio.SelectorEventLoop,
    )


def test_database_generated_defaults(
    integration_settings: DatabaseSettings,
) -> None:
    """Verify PostgreSQL-generated UUIDs and timestamps."""

    async def verify() -> None:

        async with probe_sessions(integration_settings) as factory:
            async with factory.begin() as session:
                result = await session.execute(
                    text(
                        """
                        INSERT INTO integration_project_probe
                            (name)
                        VALUES
                            (:name)
                        RETURNING
                            id,
                            created_at,
                            updated_at
                        """
                    ),
                    {"name": "Database Default Project"},
                )

                project_id, created_at, updated_at = result.one()

                assert isinstance(project_id, UUID)

                assert created_at.tzinfo is not None

                assert updated_at.tzinfo is not None

                assert created_at == updated_at

            async with factory() as session:
                repository = BaseRepository(
                    IntegrationProject,
                    session,
                )

                project = await repository.get_by_id(project_id)

                assert project is not None

                assert project.created_at == created_at

                assert project.updated_at == updated_at

    asyncio.run(
        verify(),
        loop_factory=asyncio.SelectorEventLoop,
    )


def test_constraint_failure_rolls_back_transaction(
    integration_settings: DatabaseSettings,
) -> None:
    """Verify transaction atomicity after a constraint failure."""

    async def verify() -> None:

        async with probe_sessions(integration_settings) as factory:
            with pytest.raises(IntegrityError):
                async with factory.begin() as session:
                    repository = BaseRepository(
                        IntegrationProject,
                        session,
                    )

                    await repository.create(
                        IntegrationProject(name="Duplicate Project")
                    )

                    await repository.create(
                        IntegrationProject(name="Duplicate Project")
                    )

            async with factory() as session:
                repository = BaseRepository(
                    IntegrationProject,
                    session,
                )

                records = await repository.list_all()

                assert records == []

    asyncio.run(
        verify(),
        loop_factory=asyncio.SelectorEventLoop,
    )
