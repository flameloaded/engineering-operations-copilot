"""Create normalized AI conversations and messages."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_conversations",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "owner_id",
            sa.Uuid(),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            sa.Uuid(),
            nullable=False,
        ),
        sa.Column(
            "title",
            sa.String(length=200),
            nullable=False,
        ),
        sa.Column(
            "revision",
            sa.Integer(),
            nullable=False,
        ),
        sa.Column(
            "requires_github_access",
            sa.Boolean(),
            server_default=sa.true(),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint(
            "id",
            name=op.f("pk_ai_conversations"),
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["users.id"],
            name=op.f("fk_ai_conversations_owner_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_ai_conversations_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "revision BETWEEN 1 AND 500",
            name=op.f("ck_ai_conversations_revision_valid"),
        ),
        sa.CheckConstraint(
            "length(btrim(title)) > 0",
            name=op.f("ck_ai_conversations_title_not_blank"),
        ),
    )

    op.create_index(
        op.f("ix_ai_conversations_project_id"),
        "ai_conversations",
        ["project_id"],
    )

    op.create_index(
        op.f("ix_ai_conversations_owner_id_project_id_updated_at"),
        "ai_conversations",
        ["owner_id", "project_id", "updated_at"],
    )

    op.create_index(
        op.f("ix_ai_conversations_updated_at"),
        "ai_conversations",
        ["updated_at"],
    )

    op.create_table(
        "ai_conversation_messages",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "conversation_id",
            sa.Uuid(),
            nullable=False,
        ),
        sa.Column(
            "role",
            sa.String(length=20),
            nullable=False,
        ),
        sa.Column(
            "content",
            sa.Text(),
            nullable=False,
        ),
        sa.Column(
            "structured_response",
            postgresql.JSONB(none_as_null=True),
            nullable=True,
        ),
        sa.Column(
            "sequence_number",
            sa.Integer(),
            nullable=False,
        ),
        sa.Column(
            "model_name",
            sa.String(length=128),
            nullable=True,
        ),
        sa.Column(
            "prompt_version",
            sa.String(length=32),
            nullable=True,
        ),
        sa.Column(
            "input_tokens",
            sa.Integer(),
            nullable=True,
        ),
        sa.Column(
            "output_tokens",
            sa.Integer(),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint(
            "id",
            name=op.f("pk_ai_conversation_messages"),
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["ai_conversations.id"],
            name=op.f("fk_ai_conversation_messages_conversation_id_ai_conversations"),
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "conversation_id",
            "sequence_number",
            name=op.f("uq_ai_conversation_messages_conversation_id_sequence_number"),
        ),
        sa.CheckConstraint(
            "role IN ('user', 'assistant')",
            name=op.f("ck_ai_conversation_messages_role_valid"),
        ),
        sa.CheckConstraint(
            "sequence_number BETWEEN 1 AND 1000",
            name=op.f("ck_ai_conversation_messages_sequence_valid"),
        ),
        sa.CheckConstraint(
            "length(btrim(content)) > 0",
            name=op.f("ck_ai_conversation_messages_content_not_blank"),
        ),
        sa.CheckConstraint(
            "(role = 'user' "
            "AND mod(sequence_number, 2) = 1 "
            "AND length(content) <= 2000) "
            "OR "
            "(role = 'assistant' "
            "AND mod(sequence_number, 2) = 0 "
            "AND length(content) <= 2000)",
            name=op.f("ck_ai_conversation_messages_role_sequence_valid"),
        ),
        sa.CheckConstraint(
            "(role = 'user' "
            "AND structured_response IS NULL "
            "AND model_name IS NULL "
            "AND prompt_version IS NULL "
            "AND input_tokens IS NULL "
            "AND output_tokens IS NULL) "
            "OR "
            "(role = 'assistant' "
            "AND structured_response IS NOT NULL "
            "AND jsonb_typeof(structured_response) = 'object' "
            "AND model_name IS NOT NULL "
            "AND length(btrim(model_name)) > 0 "
            "AND prompt_version IS NOT NULL "
            "AND length(btrim(prompt_version)) > 0)",
            name=op.f("ck_ai_conversation_messages_role_payload_valid"),
        ),
        sa.CheckConstraint(
            "input_tokens IS NULL OR input_tokens >= 0",
            name=op.f("ck_ai_conversation_messages_input_tokens_valid"),
        ),
        sa.CheckConstraint(
            "output_tokens IS NULL OR output_tokens >= 0",
            name=op.f("ck_ai_conversation_messages_output_tokens_valid"),
        ),
    )


def downgrade() -> None:
    op.drop_table("ai_conversation_messages")

    op.drop_index(
        op.f("ix_ai_conversations_updated_at"),
        table_name="ai_conversations",
    )

    op.drop_index(
        op.f("ix_ai_conversations_owner_id_project_id_updated_at"),
        table_name="ai_conversations",
    )

    op.drop_index(
        op.f("ix_ai_conversations_project_id"),
        table_name="ai_conversations",
    )

    op.drop_table("ai_conversations")
