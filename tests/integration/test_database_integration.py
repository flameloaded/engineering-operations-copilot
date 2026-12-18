import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from httpx import ASGITransport, AsyncClient
from sqlalchemy import MetaData, String, insert, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.sql.dml import Insert

from app.core.config import Settings
from app.db.base import NAMING_CONVENTION
from app.db.config import DatabaseSettings
from app.db.engine import build_database_engine
from app.db.mixins import TimestampMixin, UUIDPrimaryKeyMixin
from app.db.repository import BaseRepository
from app.db.session import DatabaseSession, build_session_factory
from app.main import create_app
from app.modules.permissions.models import Permission
from app.modules.roles.enums import RoleAssignmentScope
from app.modules.roles.models import Role, RolePermission, UserRole
from app.modules.teams.models import Team, TeamMembership
from app.modules.users.models import User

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

    scripts = ScriptDirectory.from_config(config)

    expected_head = scripts.get_current_head()

    assert expected_head is not None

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

        assert revision == expected_head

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

    assert revision == expected_head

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


def test_iam_assignment_constraints(
    integration_settings: DatabaseSettings,
) -> None:
    """Verify IAM constraints against real PostgreSQL."""

    config = Config(str(PROJECT_ROOT / "alembic.ini"))

    config.attributes["configure_logging"] = False
    config.attributes["database_settings"] = integration_settings

    async def verify() -> None:
        engine = build_database_engine(integration_settings)

        try:
            await verify_test_database(engine)

            async with engine.connect() as connection:
                transaction = await connection.begin()

                try:
                    user_id = uuid4()
                    backend_id = uuid4()
                    frontend_id = uuid4()
                    global_role_id = uuid4()
                    team_role_id = uuid4()
                    permission_id = uuid4()

                    await connection.execute(
                        insert(User).values(
                            id=user_id,
                            email=f"{user_id}@example.com",
                        )
                    )

                    await connection.execute(
                        insert(Team).values(
                            id=backend_id,
                            name="Backend Engineering",
                            slug=f"backend-{backend_id.hex}",
                        )
                    )

                    await connection.execute(
                        insert(Team).values(
                            id=frontend_id,
                            name="Frontend Engineering",
                            slug=f"frontend-{frontend_id.hex}",
                        )
                    )

                    await connection.execute(
                        insert(TeamMembership).values(
                            user_id=user_id,
                            team_id=backend_id,
                        )
                    )

                    await connection.execute(
                        insert(Role).values(
                            id=global_role_id,
                            key=f"admin_{global_role_id.hex}",
                            name="Test Administrator",
                            assignment_scope=RoleAssignmentScope.GLOBAL,
                        )
                    )

                    await connection.execute(
                        insert(Role).values(
                            id=team_role_id,
                            key=f"lead_{team_role_id.hex}",
                            name="Test Team Lead",
                            assignment_scope=RoleAssignmentScope.TEAM,
                        )
                    )

                    await connection.execute(
                        insert(Permission).values(
                            id=permission_id,
                            code="task:assign:team",
                        )
                    )

                    global_assignment = insert(UserRole).values(
                        user_id=user_id,
                        role_id=global_role_id,
                        team_id=None,
                        assignment_scope=RoleAssignmentScope.GLOBAL,
                    )

                    team_assignment = insert(UserRole).values(
                        user_id=user_id,
                        role_id=team_role_id,
                        team_id=backend_id,
                        assignment_scope=RoleAssignmentScope.TEAM,
                    )

                    role_permission = insert(RolePermission).values(
                        role_id=team_role_id,
                        permission_id=permission_id,
                    )

                    await connection.execute(global_assignment)
                    await connection.execute(team_assignment)
                    await connection.execute(role_permission)

                    async def reject(
                        statement: Insert,
                        expected_sqlstate: str,
                    ) -> None:
                        with pytest.raises(IntegrityError) as error:
                            async with connection.begin_nested():
                                await connection.execute(statement)

                        assert (
                            getattr(
                                error.value.orig,
                                "sqlstate",
                                None,
                            )
                            == expected_sqlstate
                        )

                    # Reject a duplicate global role.
                    await reject(
                        global_assignment,
                        "23505",
                    )

                    # Reject a duplicate team role.
                    await reject(
                        team_assignment,
                        "23505",
                    )

                    # Reject a duplicate role-permission mapping.
                    await reject(
                        role_permission,
                        "23505",
                    )

                    # Reject a team assignment without team context.
                    await reject(
                        insert(UserRole).values(
                            user_id=user_id,
                            role_id=team_role_id,
                            team_id=None,
                            assignment_scope=RoleAssignmentScope.TEAM,
                        ),
                        "23514",
                    )

                    # Reject a global assignment with a team ID.
                    await reject(
                        insert(UserRole).values(
                            user_id=user_id,
                            role_id=global_role_id,
                            team_id=backend_id,
                            assignment_scope=RoleAssignmentScope.GLOBAL,
                        ),
                        "23514",
                    )

                    # Reject an attempt to assign a team role globally.
                    await reject(
                        insert(UserRole).values(
                            user_id=user_id,
                            role_id=team_role_id,
                            team_id=None,
                            assignment_scope=RoleAssignmentScope.GLOBAL,
                        ),
                        "23503",
                    )

                    # Reject a team role where membership does not exist.
                    await reject(
                        insert(UserRole).values(
                            user_id=user_id,
                            role_id=team_role_id,
                            team_id=frontend_id,
                            assignment_scope=RoleAssignmentScope.TEAM,
                        ),
                        "23503",
                    )

                    # Reject a permission with an unsupported scope.
                    await reject(
                        insert(Permission).values(
                            code="task:read:department",
                        ),
                        "23514",
                    )

                finally:
                    await transaction.rollback()

        finally:
            await engine.dispose()

    async def confirm_test_database() -> None:
        engine = build_database_engine(integration_settings)

        try:
            await verify_test_database(engine)

        finally:
            await engine.dispose()

    asyncio.run(
        confirm_test_database(),
        loop_factory=asyncio.SelectorEventLoop,
    )

    command.upgrade(config, "head")

    asyncio.run(
        verify(),
        loop_factory=asyncio.SelectorEventLoop,
    )


def test_ai_conversation_database_constraints(
    integration_settings: DatabaseSettings,
) -> None:
    """Verify conversation integrity using real PostgreSQL."""

    from sqlalchemy import delete, func, select

    from app.ai.conversations.enums import MessageRole
    from app.ai.conversations.models import (
        AIConversation,
        AIConversationMessage,
    )
    from app.modules.projects.models import Project

    async def guard() -> None:
        engine = build_database_engine(integration_settings)

        try:
            await verify_test_database(engine)

        finally:
            await engine.dispose()

    asyncio.run(
        guard(),
        loop_factory=asyncio.SelectorEventLoop,
    )

    config = Config(str(PROJECT_ROOT / "alembic.ini"))

    config.attributes["configure_logging"] = False

    config.attributes["database_settings"] = integration_settings

    command.upgrade(config, "head")

    async def verify() -> None:
        engine = build_database_engine(integration_settings)

        factory = build_session_factory(engine)

        owner_id = uuid4()
        team_id = uuid4()
        project_id = uuid4()
        conversation_id = uuid4()

        try:
            async with factory() as session:
                # Create the conversation owner.
                session.add(
                    User(
                        id=owner_id,
                        email=f"{owner_id}@example.com",
                    )
                )

                # Create an engineering team.
                session.add(
                    Team(
                        id=team_id,
                        name="AI conversation test",
                        slug=f"ai-{team_id.hex}",
                    )
                )

                await session.flush()

                # Create the engineering project.
                session.add(
                    Project(
                        id=project_id,
                        team_id=team_id,
                        name="AI conversation test project",
                    )
                )

                await session.flush()

                # Create the conversation.
                conversation = AIConversation(
                    id=conversation_id,
                    owner_id=owner_id,
                    project_id=project_id,
                    title="Engineering project analysis",
                    revision=1,
                )

                session.add(conversation)

                await session.flush()
                await session.refresh(conversation)

                # Verify the restrictive security default.
                assert conversation.requires_github_access is True

                # Create a valid user message.
                session.add(
                    AIConversationMessage(
                        conversation_id=conversation_id,
                        role=MessageRole.USER.value,
                        content="Analyze the project.",
                        sequence_number=1,
                    )
                )

                # Create a valid assistant message.
                session.add(
                    AIConversationMessage(
                        conversation_id=conversation_id,
                        role=MessageRole.ASSISTANT.value,
                        content="Insufficient engineering data.",
                        sequence_number=2,
                        model_name="test-model",
                        prompt_version="1.2.0",
                        structured_response={
                            "summary": ("Insufficient engineering data."),
                            "findings": [],
                            "risks": [],
                            "recommendations": [],
                            "limitations": ["No project metrics were provided."],
                        },
                    )
                )

                await session.flush()

                # Reject duplicate message sequences.
                with pytest.raises(IntegrityError):
                    async with session.begin_nested():
                        session.add(
                            AIConversationMessage(
                                conversation_id=conversation_id,
                                role=MessageRole.USER.value,
                                content="Duplicate question.",
                                sequence_number=1,
                            )
                        )

                        await session.flush()

                # Reject unsupported message roles.
                with pytest.raises(IntegrityError):
                    async with session.begin_nested():
                        session.add(
                            AIConversationMessage(
                                conversation_id=conversation_id,
                                role="system",
                                content="Invalid message role.",
                                sequence_number=3,
                            )
                        )

                        await session.flush()

                # Reject assistant metadata on user messages.
                with pytest.raises(IntegrityError):
                    async with session.begin_nested():
                        session.add(
                            AIConversationMessage(
                                conversation_id=conversation_id,
                                role=MessageRole.USER.value,
                                content="Invalid metadata.",
                                sequence_number=3,
                                model_name="test-model",
                            )
                        )

                        await session.flush()

                # Reject assistant messages without a response.
                with pytest.raises(IntegrityError):
                    async with session.begin_nested():
                        session.add(
                            AIConversationMessage(
                                conversation_id=conversation_id,
                                role=MessageRole.ASSISTANT.value,
                                content="Invalid assistant response.",
                                sequence_number=4,
                                model_name="test-model",
                                prompt_version="1.2.0",
                            )
                        )

                        await session.flush()

                # Reject incorrect message ordering.
                with pytest.raises(IntegrityError):
                    async with session.begin_nested():
                        session.add(
                            AIConversationMessage(
                                conversation_id=conversation_id,
                                role=MessageRole.USER.value,
                                content="Incorrect sequence.",
                                sequence_number=4,
                            )
                        )

                        await session.flush()

                # Reject negative token usage.
                with pytest.raises(IntegrityError):
                    async with session.begin_nested():
                        session.add(
                            AIConversationMessage(
                                conversation_id=conversation_id,
                                role=MessageRole.ASSISTANT.value,
                                content="Test response.",
                                sequence_number=4,
                                model_name="test-model",
                                prompt_version="1.2.0",
                                structured_response={
                                    "summary": "Test response.",
                                    "findings": [],
                                    "risks": [],
                                    "recommendations": [],
                                    "limitations": [],
                                },
                                input_tokens=-1,
                            )
                        )

                        await session.flush()

                # Verify only the two valid messages remain.
                count = await session.scalar(
                    select(func.count())
                    .select_from(AIConversationMessage)
                    .where(AIConversationMessage.conversation_id == conversation_id)
                )

                assert count == 2

                # Delete the parent conversation.
                await session.execute(
                    delete(AIConversation).where(AIConversation.id == conversation_id)
                )

                # Verify cascading message deletion.
                remaining = await session.scalar(
                    select(func.count())
                    .select_from(AIConversationMessage)
                    .where(AIConversationMessage.conversation_id == conversation_id)
                )

                assert remaining == 0

                # Do not permanently retain test records.
                await session.rollback()

        finally:
            await engine.dispose()

    asyncio.run(
        verify(),
        loop_factory=asyncio.SelectorEventLoop,
    )


def test_secure_persistent_conversations(
    integration_settings: DatabaseSettings,
) -> None:
    """Verify secure conversation persistence using PostgreSQL."""

    from datetime import UTC, datetime, timedelta
    from unittest.mock import AsyncMock, MagicMock, patch

    from langchain_core.messages import AIMessage
    from pydantic import SecretStr
    from sqlalchemy import delete, select, update
    from sqlalchemy.dialects.postgresql import insert as pg_insert

    from app.ai.config import AISettings
    from app.ai.conversations.models import (
        AIConversation,
        AIConversationMessage,
    )
    from app.ai.conversations.repository import (
        PostgresConversationStore,
    )
    from app.ai.conversations.schemas import (
        AssistantMessageMetadata,
        ConversationRename,
    )
    from app.ai.conversations.store import ConversationHistory
    from app.ai.exceptions import AIConversationConflictError
    from app.ai.schemas import (
        EngineeringAIResponse,
        EngineeringQuestion,
    )
    from app.ai.service import EngineeringCopilotService
    from app.core.exceptions import ForbiddenError, NotFoundError
    from app.modules.audit.models import AuditLog
    from app.modules.permissions.policy import Principal
    from app.modules.projects.models import Project
    from app.modules.users.enums import UserStatus
    from app.shared.constants import (
        AI_CONVERSATION_DELETE_AUDIT_ACTION,
        AI_CONVERSATION_RENAME_AUDIT_ACTION,
        AI_CONVERSATION_RETENTION_DAYS,
    )

    async def guard() -> None:
        engine = build_database_engine(integration_settings)

        try:
            await verify_test_database(engine)
        finally:
            await engine.dispose()

    asyncio.run(
        guard(),
        loop_factory=asyncio.SelectorEventLoop,
    )

    config = Config(str(PROJECT_ROOT / "alembic.ini"))

    config.attributes["configure_logging"] = False
    config.attributes["database_settings"] = integration_settings

    command.upgrade(config, "head")

    async def verify() -> None:
        engine = build_database_engine(integration_settings)

        factory = build_session_factory(engine)

        owner_id = uuid4()
        other_user_id = uuid4()
        team_id = uuid4()
        project_id = uuid4()
        other_project_id = uuid4()
        role_id = uuid4()

        permission_ids: dict[str, UUID] = {}
        created_permissions: list[UUID] = []

        try:
            # -----------------------------------------
            # 1. Create test users, team and role.
            # -----------------------------------------

            async with factory.begin() as session:
                for user_id in (owner_id, other_user_id):
                    session.add(
                        User(
                            id=user_id,
                            email=f"{user_id}@example.com",
                            status=UserStatus.ACTIVE,
                            password_hash="test-only-hash",
                        )
                    )

                session.add(
                    Team(
                        id=team_id,
                        name="Conversation security team",
                        slug=f"conv-{team_id.hex}",
                    )
                )

                session.add(
                    Role(
                        id=role_id,
                        key=f"conv_{role_id.hex}",
                        name="Conversation test role",
                        assignment_scope=(RoleAssignmentScope.TEAM),
                    )
                )

                await session.flush()

                # -----------------------------------------
                # 2. Create engineering projects.
                # -----------------------------------------

                for current_project_id in (
                    project_id,
                    other_project_id,
                ):
                    session.add(
                        Project(
                            id=current_project_id,
                            team_id=team_id,
                            name="Conversation test project",
                        )
                    )

                # Assign both users to the same team.
                for user_id in (owner_id, other_user_id):
                    session.add(
                        TeamMembership(
                            user_id=user_id,
                            team_id=team_id,
                        )
                    )

                await session.flush()

                for user_id in (owner_id, other_user_id):
                    session.add(
                        UserRole(
                            user_id=user_id,
                            role_id=role_id,
                            team_id=team_id,
                            assignment_scope=(RoleAssignmentScope.TEAM),
                        )
                    )

                # -----------------------------------------
                # 3. Create required permissions.
                # -----------------------------------------

                for code in (
                    "report:read:team",
                    "task:read:team",
                    "github:read:team",
                ):
                    created_id = await session.scalar(
                        pg_insert(Permission)
                        .values(code=code)
                        .on_conflict_do_nothing(index_elements=[Permission.code])
                        .returning(Permission.id)
                    )

                    if created_id is not None:
                        created_permissions.append(created_id)

                    permission_id = await session.scalar(
                        select(Permission.id).where(Permission.code == code)
                    )

                    assert permission_id is not None

                    permission_ids[code] = permission_id

                # Initially grant report and task permissions,
                # but not GitHub permissions.
                for code in (
                    "report:read:team",
                    "task:read:team",
                ):
                    session.add(
                        RolePermission(
                            role_id=role_id,
                            permission_id=permission_ids[code],
                        )
                    )

            # -----------------------------------------
            # 4. Create authenticated actor identities.
            # -----------------------------------------

            owner = Principal(
                user_id=owner_id,
                memberships=frozenset(),
                grants=frozenset(),
            )

            other_user = Principal(
                user_id=other_user_id,
                memberships=frozenset(),
                grants=frozenset(),
            )

            # The repository reloads current permissions
            # directly from PostgreSQL.

            store = PostgresConversationStore(factory)

            second_store = PostgresConversationStore(factory)

            response = EngineeringAIResponse(
                summary="Project completion is 75%.",
                findings=[],
                risks=[],
                recommendations=["Investigate deployment dependencies."],
                limitations=[],
            )

            metadata = AssistantMessageMetadata(
                model_name="test-model",
                prompt_version="1.2.0",
            )

            # -----------------------------------------
            # 5. Start and persist a conversation.
            # -----------------------------------------

            prepared = await store.prepare_turn(
                owner,
                project_id,
            )

            assert not prepared.requires_github_access

            saved = await store.append_turn(
                owner,
                prepared,
                EngineeringQuestion(question="Analyze project completion."),
                response,
                metadata,
            )

            conversation_id = saved.conversation_id

            assert saved.revision == 1

            # -----------------------------------------
            # 6. Verify persistent transcript retrieval.
            # -----------------------------------------

            messages = await second_store.list_messages(
                owner,
                project_id,
                conversation_id,
            )

            assert len(messages) == 2

            assert messages[0].role.value == "user"
            assert messages[1].role.value == "assistant"

            assert messages[1].structured_response == response

            # -----------------------------------------
            # 7. Verify cursor-based pagination.
            # -----------------------------------------

            first_page = await store.list_messages(
                owner,
                project_id,
                conversation_id,
                limit=1,
            )

            second_page = await store.list_messages(
                owner,
                project_id,
                conversation_id,
                after_sequence=first_page[0].sequence_number,
                limit=1,
            )

            assert first_page[0].sequence_number == 1
            assert second_page[0].sequence_number == 2

            # -----------------------------------------
            # 8. Verify message-level search.
            # -----------------------------------------

            matches = await store.search_messages(
                owner,
                project_id,
                conversation_id,
                "deployment",
            )

            assert len(matches) == 1
            assert matches[0].sequence_number == 2

            # Verify SQL wildcard characters are escaped.
            matches = await store.search_messages(
                owner,
                project_id,
                conversation_id,
                "%",
            )

            assert len(matches) == 1
            assert matches[0].sequence_number == 2

            # -----------------------------------------
            # 9. Verify conversation ownership security.
            # -----------------------------------------

            with pytest.raises(NotFoundError):
                await store.list_messages(
                    other_user,
                    project_id,
                    conversation_id,
                )

            with pytest.raises(NotFoundError):
                await store.search_messages(
                    other_user,
                    project_id,
                    conversation_id,
                    "completion",
                )

            with pytest.raises(NotFoundError):
                await store.delete_conversation(
                    other_user,
                    project_id,
                    conversation_id,
                )

            # -----------------------------------------
            # 10. Verify cross-project isolation.
            # -----------------------------------------

            with pytest.raises(NotFoundError):
                await store.get_conversation(
                    owner,
                    other_project_id,
                    conversation_id,
                )

            # -----------------------------------------
            # 11. Verify conversation title updates
            # and transactional audit logging.
            # -----------------------------------------

            original = await store.get_conversation(
                owner,
                project_id,
                conversation_id,
            )

            # Simulate an audit logging failure.
            with patch(
                "app.ai.conversations.repository.record",
                side_effect=RuntimeError("Audit unavailable"),
            ):
                with pytest.raises(
                    RuntimeError,
                    match="Audit unavailable",
                ):
                    await store.rename_conversation(
                        owner,
                        project_id,
                        conversation_id,
                        ConversationRename(
                            title="This title must not persist",
                        ),
                    )

                with pytest.raises(
                    RuntimeError,
                    match="Audit unavailable",
                ):
                    await store.delete_conversation(
                        owner,
                        project_id,
                        conversation_id,
                    )

            # Both failed operations must roll back.
            unchanged = await store.get_conversation(
                owner,
                project_id,
                conversation_id,
            )

            assert unchanged.title == original.title

            assert unchanged.revision == original.revision

            messages = await store.list_messages(
                owner,
                project_id,
                conversation_id,
            )

            assert len(messages) == 2

            async with factory() as session:
                audit_records = (
                    await session.scalars(
                        select(AuditLog).where(
                            AuditLog.resource_id == conversation_id,
                        )
                    )
                ).all()

                assert len(audit_records) == 0

            # Perform an authorised rename.
            await store.rename_conversation(
                owner,
                project_id,
                conversation_id,
                ConversationRename(
                    title="Updated engineering conversation",
                ),
            )

            summary = await store.get_conversation(
                owner,
                project_id,
                conversation_id,
            )

            assert summary.title == ("Updated engineering conversation")

            assert summary.revision == original.revision

            assert summary.updated_at == original.updated_at

            # Verify the committed audit record.
            async with factory() as session:
                audit_records = (
                    await session.scalars(
                        select(AuditLog).where(
                            AuditLog.resource_id == conversation_id,
                        )
                    )
                ).all()

                assert len(audit_records) == 1

                audit_log = audit_records[0]

                assert audit_log.actor_id == owner_id

                assert audit_log.action == (AI_CONVERSATION_RENAME_AUDIT_ACTION)

                assert audit_log.resource_id == conversation_id

            # -----------------------------------------
            # 12. Grant GitHub access.
            # -----------------------------------------

            async with factory.begin() as session:
                session.add(
                    RolePermission(
                        role_id=role_id,
                        permission_id=permission_ids["github:read:team"],
                    )
                )

            prepared_a = await store.prepare_turn(
                owner,
                project_id,
                conversation_id,
            )

            prepared_b = await second_store.prepare_turn(
                owner,
                project_id,
                conversation_id,
            )

            assert prepared_a.requires_github_access
            assert prepared_b.requires_github_access

            # -----------------------------------------
            # 13. Verify concurrent update protection.
            # -----------------------------------------

            results = await asyncio.gather(
                store.append_turn(
                    owner,
                    prepared_a,
                    EngineeringQuestion(question="Concurrent request A."),
                    response,
                    metadata,
                ),
                second_store.append_turn(
                    owner,
                    prepared_b,
                    EngineeringQuestion(question="Concurrent request B."),
                    response,
                    metadata,
                ),
                return_exceptions=True,
            )

            # Exactly one request must succeed.
            assert (
                sum(isinstance(result, ConversationHistory) for result in results) == 1
            )

            # The other request must be rejected.
            assert (
                sum(
                    isinstance(
                        result,
                        AIConversationConflictError,
                    )
                    for result in results
                )
                == 1
            )

            messages = await store.list_messages(
                owner,
                project_id,
                conversation_id,
            )

            assert [message.sequence_number for message in messages] == [1, 2, 3, 4]

            # -----------------------------------------
            # 14. Verify permission revocation.
            # -----------------------------------------

            pending = await store.prepare_turn(
                owner,
                project_id,
                conversation_id,
            )

            async with factory.begin() as session:
                await session.execute(
                    delete(RolePermission).where(
                        RolePermission.role_id == role_id,
                        RolePermission.permission_id
                        == permission_ids["github:read:team"],
                    )
                )

            # Restricted conversations must be hidden.
            conversations = await store.list_conversations(
                owner,
                project_id,
            )

            assert conversations == []

            # Historical transcripts must be inaccessible.
            with pytest.raises(ForbiddenError):
                await store.list_messages(
                    owner,
                    project_id,
                    conversation_id,
                )

            # Search must also respect revoked permissions.
            with pytest.raises(ForbiddenError):
                await store.search_messages(
                    owner,
                    project_id,
                    conversation_id,
                    "deployment",
                )

            # A previously prepared request cannot bypass
            # permission revocation.
            with pytest.raises(ForbiddenError):
                await store.append_turn(
                    owner,
                    pending,
                    EngineeringQuestion(question="Attempt after revocation."),
                    response,
                    metadata,
                )

            # -----------------------------------------
            # 15. Verify owner-scoped deletion,
            # cascade deletion and audit logging.
            # -----------------------------------------

            await store.delete_conversation(
                owner,
                project_id,
                conversation_id,
            )

            with pytest.raises(NotFoundError):
                await store.get_conversation(
                    owner,
                    project_id,
                    conversation_id,
                )

            async with factory() as session:
                conversation = await session.get(
                    AIConversation,
                    conversation_id,
                )

                assert conversation is None

                messages = (
                    await session.scalars(
                        select(AIConversationMessage).where(
                            AIConversationMessage.conversation_id == conversation_id,
                        )
                    )
                ).all()

                assert len(messages) == 0

                audit_records = (
                    await session.scalars(
                        select(AuditLog).where(
                            AuditLog.resource_id == conversation_id,
                        )
                    )
                ).all()

                assert len(audit_records) == 2

                assert {row.action for row in audit_records} == {
                    AI_CONVERSATION_RENAME_AUDIT_ACTION,
                    AI_CONVERSATION_DELETE_AUDIT_ACTION,
                }

                assert all(row.actor_id == owner_id for row in audit_records)

                assert all(row.resource_id == conversation_id for row in audit_records)

            # -----------------------------------------
            # 15B. Prevent deleted conversation
            # resurrection by a previously prepared turn.
            # -----------------------------------------

            prepared = await store.prepare_turn(
                owner,
                project_id,
            )

            saved = await store.append_turn(
                owner,
                prepared,
                EngineeringQuestion(
                    question="Prepare a deletion security test.",
                ),
                response,
                metadata,
            )

            deleted_conversation_id = saved.conversation_id

            # Prepare a follow-up while the conversation
            # still exists.
            pending_turn = await second_store.prepare_turn(
                owner,
                project_id,
                deleted_conversation_id,
            )

            assert pending_turn.history.revision == 1

            # Delete the existing conversation.
            await store.delete_conversation(
                owner,
                project_id,
                deleted_conversation_id,
            )

            # Attempt to persist the previously prepared
            # follow-up after deletion.
            with pytest.raises(NotFoundError):
                await second_store.append_turn(
                    owner,
                    pending_turn,
                    EngineeringQuestion(
                        question="Attempt to continue deleted history.",
                    ),
                    response,
                    metadata,
                )

            # Confirm the parent and all messages
            # remain deleted.
            async with factory() as session:
                deleted_conversation = await session.get(
                    AIConversation,
                    deleted_conversation_id,
                )

                assert deleted_conversation is None

                remaining_messages = (
                    await session.scalars(
                        select(AIConversationMessage).where(
                            AIConversationMessage.conversation_id
                            == deleted_conversation_id,
                        )
                    )
                ).all()

                assert len(remaining_messages) == 0

            # -----------------------------------------
            # 16. Verify retention and expiration.
            # -----------------------------------------

            prepared = await store.prepare_turn(
                owner,
                project_id,
            )

            saved = await store.append_turn(
                owner,
                prepared,
                EngineeringQuestion(question="Retention test."),
                response,
                metadata,
            )

            expired_at = datetime.now(UTC) - timedelta(
                days=AI_CONVERSATION_RETENTION_DAYS + 1
            )

            async with factory.begin() as session:
                await session.execute(
                    update(AIConversation)
                    .where(AIConversation.id == saved.conversation_id)
                    .values(updated_at=expired_at)
                )

            # Expired conversations must be inaccessible.
            with pytest.raises(NotFoundError):
                await store.list_messages(
                    owner,
                    project_id,
                    saved.conversation_id,
                )

            # Physically remove expired records.
            assert await store.purge_expired() >= 1

            async with factory() as session:
                assert (
                    await session.get(
                        AIConversation,
                        saved.conversation_id,
                    )
                    is None
                )

                # -----------------------------------------
            # 18. Verify persistent Copilot integration.
            # -----------------------------------------

            settings = AISettings(
                enabled=True,
                model_name="test-model",
                api_key=SecretStr("test-api-key"),
                _env_file=None,
            )

            ai_response = EngineeringAIResponse(
                summary="No engineering tasks are available.",
                findings=[],
                risks=[],
                recommendations=[],
                limitations=[],
            )

            provider_result = {
                "raw": AIMessage(
                    content="",
                    usage_metadata={
                        "input_tokens": 300,
                        "output_tokens": 50,
                        "total_tokens": 350,
                    },
                ),
                "parsed": ai_response,
                "parsing_error": None,
            }

            structured_model = MagicMock()

            structured_model.ainvoke = AsyncMock(return_value=provider_result)

            model = MagicMock()

            model.with_structured_output.return_value = structured_model

            async with factory() as request_session:
                copilot = EngineeringCopilotService(
                    session=request_session,
                    settings=settings,
                    context_session_factory=factory,
                )

                with patch(
                    "app.ai.service.create_chat_model",
                    return_value=model,
                ):
                    # Start a real persistent conversation.
                    first = await copilot.analyze_conversation(
                        actor=owner,
                        project_id=project_id,
                        question=EngineeringQuestion(question="Analyze the project."),
                        store=store,
                    )

                    assert first.response == ai_response

                    # Read it using a separate store instance.
                    messages = await second_store.list_messages(
                        owner,
                        project_id,
                        first.conversation_id,
                    )

                    assert len(messages) == 2

                    assert messages[0].role.value == "user"

                    assert messages[1].role.value == "assistant"

                    assert messages[1].structured_response == ai_response

                    assert messages[1].model_name == "test-model"
                    assert messages[1].input_tokens == 300
                    assert messages[1].output_tokens == 50

                    # Continue the same conversation.
                    second = await copilot.analyze_conversation(
                        actor=owner,
                        project_id=project_id,
                        question=EngineeringQuestion(
                            question="What should we do next?"
                        ),
                        store=second_store,
                        conversation_id=first.conversation_id,
                    )

                    assert second.conversation_id == first.conversation_id

                    messages = await store.list_messages(
                        owner,
                        project_id,
                        first.conversation_id,
                    )

                    assert [message.sequence_number for message in messages] == [
                        1,
                        2,
                        3,
                        4,
                    ]

                    # Confirm that the historical question
                    # was included in the follow-up prompt.
                    prompt_messages = structured_model.ainvoke.await_args.args[0]

                    assert any(
                        "Analyze the project." in message.content
                        for message in prompt_messages
                        if isinstance(message.content, str)
                    )

                    # Grant GitHub permission for the next turn.
                    async with factory.begin() as session:
                        session.add(
                            RolePermission(
                                role_id=role_id,
                                permission_id=permission_ids["github:read:team"],
                            )
                        )

                    # Simulate permission revocation while
                    # the external model is generating.
                    async def generate_after_revocation(
                        prompt_messages,
                    ):
                        async with factory.begin() as session:
                            await session.execute(
                                delete(RolePermission).where(
                                    RolePermission.role_id == role_id,
                                    RolePermission.permission_id
                                    == permission_ids["github:read:team"],
                                )
                            )

                        return provider_result

                    structured_model.ainvoke.side_effect = generate_after_revocation

                    # The service must reject the response
                    # rather than save it after revocation.
                    with pytest.raises(ForbiddenError):
                        await copilot.analyze_conversation(
                            actor=owner,
                            project_id=project_id,
                            question=EngineeringQuestion(
                                question="Review the latest metrics."
                            ),
                            store=store,
                            conversation_id=first.conversation_id,
                        )

                    # The previous unrestricted conversation
                    # must remain unchanged.
                    summary = await store.get_conversation(
                        owner,
                        project_id,
                        first.conversation_id,
                    )

                    assert summary.revision == 2

                    messages = await store.list_messages(
                        owner,
                        project_id,
                        first.conversation_id,
                    )

                    assert [message.sequence_number for message in messages] == [
                        1,
                        2,
                        3,
                        4,
                    ]

        finally:
            # -----------------------------------------
            # 17. Clean up test records.
            # -----------------------------------------

            try:
                async with factory.begin() as session:
                    await session.execute(
                        delete(AIConversation).where(
                            AIConversation.owner_id.in_([owner_id, other_user_id])
                        )
                    )

                    await session.execute(
                        delete(UserRole).where(UserRole.role_id == role_id)
                    )

                    await session.execute(
                        delete(RolePermission).where(RolePermission.role_id == role_id)
                    )

                    await session.execute(
                        delete(TeamMembership).where(TeamMembership.team_id == team_id)
                    )

                    await session.execute(
                        delete(Project).where(
                            Project.id.in_([project_id, other_project_id])
                        )
                    )

                    await session.execute(delete(Role).where(Role.id == role_id))

                    await session.execute(delete(Team).where(Team.id == team_id))

                    await session.execute(
                        delete(AuditLog).where(
                            AuditLog.actor_id.in_(
                                [owner_id, other_user_id],
                            )
                        )
                    )

                    await session.execute(
                        delete(User).where(
                            User.id.in_(
                                [owner_id, other_user_id],
                            )
                        )
                    )

                    if created_permissions:
                        await session.execute(
                            delete(Permission).where(
                                Permission.id.in_(created_permissions)
                            )
                        )

            finally:
                await engine.dispose()

    asyncio.run(
        verify(),
        loop_factory=asyncio.SelectorEventLoop,
    )
