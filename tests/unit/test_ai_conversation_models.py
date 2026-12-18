from io import StringIO
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import CheckConstraint, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB

from app.ai.conversations.enums import MessageRole
from app.ai.conversations.models import (
    AIConversation,
    AIConversationMessage,
)
from app.db.model_registry import metadata


def test_conversation_models_registered() -> None:
    """Verify both conversation tables are registered."""

    assert "ai_conversations" in metadata.tables
    assert "ai_conversation_messages" in metadata.tables

    assert metadata.tables["ai_conversations"] is AIConversation.__table__

    assert (
        metadata.tables["ai_conversation_messages"] is AIConversationMessage.__table__
    )


def test_message_roles_and_constraints() -> None:
    """Verify message integrity constraints are registered."""

    assert {role.value for role in MessageRole} == {
        "user",
        "assistant",
    }

    table = AIConversationMessage.__table__

    assert isinstance(
        table.c.structured_response.type,
        JSONB,
    )

    assert not table.c.conversation_id.nullable
    assert not table.c.sequence_number.nullable
    assert not table.c.role.nullable
    assert not table.c.content.nullable

    unique_constraints = [
        constraint
        for constraint in table.constraints
        if isinstance(constraint, UniqueConstraint)
    ]

    assert any(
        tuple(constraint.columns.keys())
        == (
            "conversation_id",
            "sequence_number",
        )
        for constraint in unique_constraints
    )

    checks = {
        constraint.name
        for constraint in table.constraints
        if isinstance(constraint, CheckConstraint)
    }

    expected_checks = {
        "ck_ai_conversation_messages_role_valid",
        "ck_ai_conversation_messages_sequence_valid",
        "ck_ai_conversation_messages_content_not_blank",
        "ck_ai_conversation_messages_role_sequence_valid",
        "ck_ai_conversation_messages_role_payload_valid",
        "ck_ai_conversation_messages_input_tokens_valid",
        "ck_ai_conversation_messages_output_tokens_valid",
    }

    assert expected_checks <= checks


def test_conversation_foreign_keys_cascade() -> None:
    """Verify conversation and message deletion relationships."""

    conversation_table = AIConversation.__table__

    conversation_foreign_keys = {
        foreign_key.target_fullname: foreign_key.ondelete
        for foreign_key in conversation_table.foreign_keys
    }

    assert conversation_foreign_keys == {
        "users.id": "CASCADE",
        "projects.id": "CASCADE",
    }

    message_foreign_keys = {
        foreign_key.target_fullname: foreign_key.ondelete
        for foreign_key in (AIConversationMessage.__table__.foreign_keys)
    }

    assert message_foreign_keys == {
        "ai_conversations.id": "CASCADE",
    }


def test_conversation_migration_sql() -> None:
    """Verify offline upgrade and downgrade SQL generation."""

    project_root = Path(__file__).resolve().parents[2]

    output = StringIO()

    config = Config(
        str(project_root / "alembic.ini"),
        output_buffer=output,
    )

    config.attributes["configure_logging"] = False

    command.upgrade(
        config,
        "0003:0004",
        sql=True,
    )

    sql = output.getvalue()

    assert "CREATE TABLE ai_conversations" in sql

    assert "CREATE TABLE ai_conversation_messages" in sql

    assert "JSONB" in sql

    assert "ON DELETE CASCADE" in sql

    assert "requires_github_access" in sql

    assert "role_payload_valid" in sql

    assert "role_sequence_valid" in sql

    output.seek(0)
    output.truncate(0)

    command.downgrade(
        config,
        "0004:0003",
        sql=True,
    )

    downgrade_sql = output.getvalue()

    assert "DROP TABLE ai_conversation_messages" in downgrade_sql

    assert "DROP TABLE ai_conversations" in downgrade_sql

    assert downgrade_sql.index(
        "DROP TABLE ai_conversation_messages"
    ) < downgrade_sql.index("DROP TABLE ai_conversations")
