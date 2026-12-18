import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.engine import ScalarResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.conversations.enums import MessageRole
from app.ai.conversations.models import (
    AIConversation,
    AIConversationMessage,
)
from app.ai.conversations.repository import PostgresConversationStore
from app.ai.conversations.schemas import (
    AssistantMessageMetadata,
    ConversationRename,
)
from app.ai.exceptions import AIConversationConflictError
from app.ai.schemas import EngineeringAIResponse, EngineeringQuestion
from app.core.exceptions import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)
from app.modules.audit.models import AuditLog
from app.modules.auth.security import digest_token
from app.modules.auth.session_binding import SessionBoundPrincipal
from app.modules.permissions.policy import Grant, Principal
from app.shared.constants import (
    AI_CONVERSATION_DELETE_AUDIT_ACTION,
    AI_CONVERSATION_MAX_TURNS,
    AI_CONVERSATION_RENAME_AUDIT_ACTION,
)


@pytest.mark.parametrize(
    "condition",
    [
        "different_session",
        "rotated_access",
        "unbound_actor",
        "unbound_prepared",
    ],
)
def test_prepared_turn_rejects_session_substitution(
    database,
    condition,
):
    """Prevent prepared turns from being reused by another session."""

    original_actor = SessionBoundPrincipal.bind(
        database.actor,
        auth_session_id=uuid4(),
        access_digest=digest_token(
            "original-access-token",
        ),
    )

    prepared = prepare_new(database)

    prepared = replace(
        prepared,
        principal=original_actor,
    )

    actor = original_actor

    if condition == "different_session":
        actor = replace(
            original_actor,
            auth_session_id=uuid4(),
        )

    elif condition == "rotated_access":
        actor = replace(
            original_actor,
            access_digest=digest_token(
                "rotated-access-token",
            ),
        )

    elif condition == "unbound_actor":
        actor = database.actor

    elif condition == "unbound_prepared":
        prepared = replace(
            prepared,
            principal=database.actor,
        )

    with pytest.raises(UnauthorizedError):
        asyncio.run(
            database.store.append_turn(
                actor,
                prepared,
                database.question,
                database.response,
                database.metadata,
            )
        )

    database.session.add_all.assert_not_called()

    database.session.flush.assert_not_awaited()


def test_bound_session_revalidated_before_persistence(
    database,
    monkeypatch,
):
    """Reject persistence when the original session becomes invalid."""

    actor = SessionBoundPrincipal.bind(
        database.actor,
        auth_session_id=uuid4(),
        access_digest=digest_token(
            "original-access-token",
        ),
    )

    revalidate = AsyncMock(
        return_value=actor,
    )

    monkeypatch.setattr(
        ("app.ai.conversations.repository.AuthService.revalidate_bound_principal"),
        revalidate,
    )

    prepared = asyncio.run(
        database.store.prepare_turn(
            actor,
            database.project_id,
        )
    )

    assert isinstance(
        prepared.principal,
        SessionBoundPrincipal,
    )

    assert actor.matches_session(
        prepared.principal,
    )

    # The session is no longer valid after AI processing.
    revalidate.side_effect = UnauthorizedError()

    with pytest.raises(UnauthorizedError):
        asyncio.run(
            database.store.append_turn(
                actor,
                prepared,
                database.question,
                database.response,
                database.metadata,
            )
        )

    assert revalidate.await_count == 2

    database.session.add_all.assert_not_called()

    database.session.flush.assert_not_awaited()


@pytest.fixture
def database(monkeypatch):
    session = MagicMock(spec=AsyncSession)

    # AsyncSession.scalars() is asynchronous, but the returned
    # ScalarResult exposes synchronous methods such as all().
    scalar_result = MagicMock(spec=ScalarResult)
    scalar_result.all.return_value = []

    session.scalars.return_value = scalar_result

    factory = MagicMock()

    factory.return_value.__aenter__.return_value = session

    factory.begin.return_value.__aenter__.return_value = session

    team_id = uuid4()
    project_id = uuid4()

    principal = Principal(
        user_id=uuid4(),
        memberships=frozenset({team_id}),
        grants=frozenset(
            {
                Grant("report:read:team", team_id),
                Grant("task:read:team", team_id),
            }
        ),
    )

    session.get.return_value = MagicMock()

    eligibility = AsyncMock(return_value=principal)

    monkeypatch.setattr(
        "app.ai.conversations.repository.eligible",
        eligibility,
    )

    project_lookup = AsyncMock(return_value=SimpleNamespace(team_id=team_id))

    monkeypatch.setattr(
        "app.ai.conversations.repository.ProjectService.get",
        project_lookup,
    )

    timestamp = datetime.now(UTC)

    conversation = AIConversation(
        id=uuid4(),
        owner_id=principal.user_id,
        project_id=project_id,
        title="Project analysis",
        revision=1,
        requires_github_access=False,
        created_at=timestamp,
        updated_at=timestamp,
    )

    response = EngineeringAIResponse(
        summary="Project analysis completed.",
        findings=[],
        risks=[],
        recommendations=[],
        limitations=[],
    )

    message = AIConversationMessage(
        id=uuid4(),
        conversation_id=conversation.id,
        role=MessageRole.ASSISTANT.value,
        content=response.summary,
        structured_response=response.model_dump(mode="json"),
        sequence_number=2,
        model_name="test-model",
        prompt_version="1.2.0",
        input_tokens=None,
        output_tokens=None,
        created_at=timestamp,
    )

    return SimpleNamespace(
        store=PostgresConversationStore(factory),
        session=session,
        factory=factory,
        actor=principal,
        team_id=team_id,
        project_id=project_id,
        conversation=conversation,
        message=message,
        eligibility=eligibility,
        project_lookup=project_lookup,
        question=EngineeringQuestion(question="Analyze the project."),
        response=response,
        metadata=AssistantMessageMetadata(
            model_name="test-model",
            prompt_version="1.2.0",
        ),
    )


def prepare_new(database):
    return asyncio.run(
        database.store.prepare_turn(
            database.actor,
            database.project_id,
        )
    )


def prepare_existing(database):
    database.session.scalar.return_value = database.conversation

    database.session.scalars.return_value.all.return_value = [
        "Latest question",
        "First question",
    ]

    return asyncio.run(
        database.store.prepare_turn(
            database.actor,
            database.project_id,
            database.conversation.id,
        )
    )


def save_turn(database, prepared):
    return asyncio.run(
        database.store.append_turn(
            database.actor,
            prepared,
            database.question,
            database.response,
            database.metadata,
        )
    )


def test_prepare_new_conversation(database):
    prepared = prepare_new(database)

    assert prepared.history.owner_id == database.actor.user_id
    assert prepared.history.project_id == database.project_id
    assert prepared.history.revision == 0
    assert prepared.history.questions == ()
    assert not prepared.requires_github_access

    database.session.add_all.assert_not_called()
    database.eligibility.assert_awaited_once()


def test_prepare_existing_conversation(database):
    prepared = prepare_existing(database)

    assert prepared.history.revision == 1

    assert prepared.history.questions == (
        "First question",
        "Latest question",
    )


def test_missing_account_rejected(database):
    database.session.get.return_value = None

    with pytest.raises(UnauthorizedError):
        prepare_new(database)

    database.project_lookup.assert_not_awaited()


def test_revoked_task_access_rejected(database):
    database.eligibility.return_value = replace(
        database.actor,
        grants=frozenset(
            {
                Grant(
                    "report:read:team",
                    database.team_id,
                )
            }
        ),
    )

    with pytest.raises(ForbiddenError):
        prepare_new(database)

    database.session.scalar.assert_not_awaited()


def test_missing_conversation_rejected(database):
    database.session.scalar.return_value = None

    with pytest.raises(NotFoundError):
        asyncio.run(
            database.store.get_conversation(
                database.actor,
                database.project_id,
                database.conversation.id,
            )
        )


def test_restricted_history_rejected(database):
    database.conversation.requires_github_access = True

    with pytest.raises(ForbiddenError):
        prepare_existing(database)

    database.session.scalars.assert_not_awaited()


def test_github_classification(database):
    database.eligibility.return_value = replace(
        database.actor,
        grants=database.actor.grants
        | {
            Grant(
                "github:read:team",
                database.team_id,
            )
        },
    )

    prepared = prepare_new(database)

    assert prepared.requires_github_access is True


def test_conversation_turn_limit(database):
    database.conversation.revision = AI_CONVERSATION_MAX_TURNS

    with pytest.raises(ConflictError):
        prepare_existing(database)


def test_save_new_turn(database):
    prepared = prepare_new(database)

    database.session.scalar.return_value = prepared.history.conversation_id

    saved = save_turn(database, prepared)

    assert saved.revision == 1

    messages = database.session.add_all.call_args.args[0]

    assert len(messages) == 2

    assert messages[0].role == "user"
    assert messages[0].sequence_number == 1
    assert messages[0].content == database.question.question

    assert messages[1].role == "assistant"
    assert messages[1].sequence_number == 2

    assert messages[1].structured_response == (
        database.response.model_dump(mode="json")
    )

    database.session.flush.assert_awaited_once()
    database.factory.begin.assert_called_once_with()


def test_save_existing_turn(database):
    prepared = prepare_existing(database)

    database.session.scalar.side_effect = [
        database.conversation,
        database.conversation.id,
    ]

    saved = save_turn(database, prepared)

    assert saved.revision == 2

    messages = database.session.add_all.call_args.args[0]

    assert messages[0].sequence_number == 3
    assert messages[1].sequence_number == 4


def test_duplicate_conversation_creation(database):
    prepared = prepare_new(database)

    database.session.scalar.return_value = None

    with pytest.raises(AIConversationConflictError):
        save_turn(database, prepared)

    database.session.add_all.assert_not_called()


def test_stale_revision_rejected(database):
    prepared = prepare_existing(database)

    database.conversation.revision = 2

    with pytest.raises(AIConversationConflictError):
        save_turn(database, prepared)

    database.session.add_all.assert_not_called()


def test_failed_revision_update_rejected(database):
    prepared = prepare_existing(database)

    database.session.scalar.side_effect = [
        database.conversation,
        None,
    ]

    with pytest.raises(AIConversationConflictError):
        save_turn(database, prepared)

    database.session.add_all.assert_not_called()


def test_foreign_prepared_turn_rejected(database):
    prepared = prepare_new(database)

    prepared = replace(
        prepared,
        history=replace(
            prepared.history,
            owner_id=uuid4(),
        ),
    )

    with pytest.raises(NotFoundError):
        save_turn(database, prepared)


def test_invalid_prepared_revision_rejected(database):
    prepared = prepare_new(database)

    prepared = replace(
        prepared,
        history=replace(
            prepared.history,
            revision=-1,
        ),
    )

    with pytest.raises(ConflictError):
        save_turn(database, prepared)


def test_github_revocation_before_persistence(database):
    database.eligibility.return_value = replace(
        database.actor,
        grants=database.actor.grants
        | {
            Grant(
                "github:read:team",
                database.team_id,
            )
        },
    )

    prepared = prepare_new(database)

    database.eligibility.return_value = database.actor

    with pytest.raises(ForbiddenError):
        save_turn(database, prepared)

    database.session.add_all.assert_not_called()


@pytest.mark.parametrize(
    ("offset", "limit"),
    [
        (-1, 20),
        (0, 0),
        (0, 101),
    ],
)
def test_invalid_pagination(database, offset, limit):
    with pytest.raises(BadRequestError):
        asyncio.run(
            database.store.list_conversations(
                database.actor,
                database.project_id,
                offset=offset,
                limit=limit,
            )
        )


@pytest.mark.parametrize("github_access", [False, True])
def test_list_conversations(database, github_access):
    if github_access:
        database.eligibility.return_value = replace(
            database.actor,
            grants=database.actor.grants
            | {
                Grant(
                    "github:read:team",
                    database.team_id,
                )
            },
        )

    database.session.scalars.return_value.all.return_value = [database.conversation]

    records = asyncio.run(
        database.store.list_conversations(
            database.actor,
            database.project_id,
        )
    )

    assert len(records) == 1

    assert records[0].id == database.conversation.id

    statement = database.session.scalars.await_args.args[0]

    sql = str(statement)

    assert "owner_id" in sql
    assert "project_id" in sql

    if not github_access:
        assert "requires_github_access IS false" in sql


def test_get_conversation(database):
    database.session.scalar.return_value = database.conversation

    result = asyncio.run(
        database.store.get_conversation(
            database.actor,
            database.project_id,
            database.conversation.id,
        )
    )

    assert result.title == database.conversation.title


@pytest.mark.parametrize("role", ["user", "assistant"])
def test_list_messages(database, role):
    database.session.scalar.return_value = database.conversation

    message = database.message

    if role == "user":
        message = AIConversationMessage(
            id=uuid4(),
            conversation_id=database.conversation.id,
            role="user",
            content="Analyze the project.",
            sequence_number=1,
            created_at=datetime.now(UTC),
        )

    database.session.scalars.return_value.all.return_value = [message]

    records = asyncio.run(
        database.store.list_messages(
            database.actor,
            database.project_id,
            database.conversation.id,
        )
    )

    assert len(records) == 1
    assert records[0].role.value == role

    if role == "assistant":
        assert records[0].structured_response == database.response

    else:
        assert records[0].structured_response is None


@pytest.mark.parametrize(
    "query",
    ["", "   ", "x" * 201],
)
def test_invalid_search_query(database, query):
    with pytest.raises(BadRequestError):
        asyncio.run(
            database.store.search_messages(
                database.actor,
                database.project_id,
                database.conversation.id,
                query,
            )
        )


def test_search_messages(database):
    database.session.scalar.return_value = database.conversation

    database.session.scalars.return_value.all.return_value = [database.message]

    records = asyncio.run(
        database.store.search_messages(
            database.actor,
            database.project_id,
            database.conversation.id,
            "project",
        )
    )

    assert len(records) == 1

    assert records[0].id == database.message.id


def test_rename_conversation(database):
    database.session.scalar.return_value = database.conversation

    asyncio.run(
        database.store.rename_conversation(
            database.actor,
            database.project_id,
            database.conversation.id,
            ConversationRename(
                title="Updated project title",
            ),
        )
    )

    database.session.execute.assert_awaited_once()

    database.session.add.assert_called_once()

    audit_log = database.session.add.call_args.args[0]

    assert isinstance(audit_log, AuditLog)

    assert audit_log.actor_id == database.actor.user_id

    assert audit_log.action == (AI_CONVERSATION_RENAME_AUDIT_ACTION)

    assert audit_log.resource_id == database.conversation.id

    database.session.flush.assert_awaited_once()


@pytest.mark.parametrize("exists", [True, False])
def test_delete_conversation(database, exists):
    database.session.scalar.return_value = database.conversation.id if exists else None

    async def execute():
        await database.store.delete_conversation(
            database.actor,
            database.project_id,
            database.conversation.id,
        )

    if exists:
        asyncio.run(execute())

        database.session.add.assert_called_once()

        audit_log = database.session.add.call_args.args[0]

        assert isinstance(audit_log, AuditLog)

        assert audit_log.actor_id == database.actor.user_id

        assert audit_log.action == (AI_CONVERSATION_DELETE_AUDIT_ACTION)

        assert audit_log.resource_id == (database.conversation.id)

        database.session.flush.assert_awaited_once()

    else:
        with pytest.raises(NotFoundError):
            asyncio.run(execute())

        database.session.add.assert_not_called()

        database.session.flush.assert_not_awaited()


def test_rename_denied_does_not_write_audit(database):
    """Do not audit an inaccessible conversation as renamed."""

    database.session.scalar.return_value = None

    with pytest.raises(NotFoundError):
        asyncio.run(
            database.store.rename_conversation(
                database.actor,
                database.project_id,
                database.conversation.id,
                ConversationRename(
                    title="Unauthorised rename",
                ),
            )
        )

    database.session.execute.assert_not_awaited()

    database.session.add.assert_not_called()

    database.session.flush.assert_not_awaited()
