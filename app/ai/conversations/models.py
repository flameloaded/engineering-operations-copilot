from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.ai.conversations.enums import MessageRole
from app.db.base import Base
from app.db.mixins import TimestampMixin, UUIDPrimaryKeyMixin
from app.shared.constants import (
    AI_CONVERSATION_MAX_MESSAGES,
    AI_CONVERSATION_MAX_TURNS,
    AI_MESSAGE_MODEL_NAME_MAX_LENGTH,
    AI_MESSAGE_PROMPT_VERSION_MAX_LENGTH,
    AI_QUESTION_MAX_LENGTH,
    AI_RESPONSE_TEXT_MAX_LENGTH,
    TITLE_MAX_LENGTH,
)


class AIConversation(
    UUIDPrimaryKeyMixin,
    TimestampMixin,
    Base,
):
    """Represent a persistent, user-owned engineering conversation."""

    __tablename__ = "ai_conversations"

    owner_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "users.id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )

    project_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "projects.id",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    )

    title: Mapped[str] = mapped_column(
        String(TITLE_MAX_LENGTH),
        nullable=False,
    )

    revision: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    requires_github_access: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=true(),
    )

    __table_args__ = (
        CheckConstraint(
            f"revision BETWEEN 1 AND {AI_CONVERSATION_MAX_TURNS}",
            name="revision_valid",
        ),
        CheckConstraint(
            "length(btrim(title)) > 0",
            name="title_not_blank",
        ),
        Index(
            None,
            "owner_id",
            "project_id",
            "updated_at",
        ),
        Index(
            None,
            "updated_at",
        ),
    )


class AIConversationMessage(
    UUIDPrimaryKeyMixin,
    Base,
):
    """Represent an individual persisted conversation message."""

    __tablename__ = "ai_conversation_messages"

    conversation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "ai_conversations.id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )

    role: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    content: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    structured_response: Mapped[dict[str, object] | None] = mapped_column(
        JSONB(none_as_null=True),
        nullable=True,
    )

    sequence_number: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    model_name: Mapped[str | None] = mapped_column(
        String(AI_MESSAGE_MODEL_NAME_MAX_LENGTH),
        nullable=True,
    )

    prompt_version: Mapped[str | None] = mapped_column(
        String(AI_MESSAGE_PROMPT_VERSION_MAX_LENGTH),
        nullable=True,
    )

    input_tokens: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    output_tokens: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    __table_args__ = (
        UniqueConstraint(
            "conversation_id",
            "sequence_number",
        ),
        CheckConstraint(
            f"role IN ('{MessageRole.USER.value}', '{MessageRole.ASSISTANT.value}')",
            name="role_valid",
        ),
        CheckConstraint(
            f"sequence_number BETWEEN 1 AND {AI_CONVERSATION_MAX_MESSAGES}",
            name="sequence_valid",
        ),
        CheckConstraint(
            "length(btrim(content)) > 0",
            name="content_not_blank",
        ),
        CheckConstraint(
            f"(role = '{MessageRole.USER.value}' "
            f"AND mod(sequence_number, 2) = 1 "
            f"AND length(content) <= {AI_QUESTION_MAX_LENGTH}) "
            f"OR "
            f"(role = '{MessageRole.ASSISTANT.value}' "
            f"AND mod(sequence_number, 2) = 0 "
            f"AND length(content) <= "
            f"{AI_RESPONSE_TEXT_MAX_LENGTH})",
            name="role_sequence_valid",
        ),
        CheckConstraint(
            f"(role = '{MessageRole.USER.value}' "
            "AND structured_response IS NULL "
            "AND model_name IS NULL "
            "AND prompt_version IS NULL "
            "AND input_tokens IS NULL "
            "AND output_tokens IS NULL) "
            "OR "
            f"(role = '{MessageRole.ASSISTANT.value}' "
            "AND structured_response IS NOT NULL "
            "AND jsonb_typeof(structured_response) = 'object' "
            "AND model_name IS NOT NULL "
            "AND length(btrim(model_name)) > 0 "
            "AND prompt_version IS NOT NULL "
            "AND length(btrim(prompt_version)) > 0)",
            name="role_payload_valid",
        ),
        CheckConstraint(
            "input_tokens IS NULL OR input_tokens >= 0",
            name="input_tokens_valid",
        ),
        CheckConstraint(
            "output_tokens IS NULL OR output_tokens >= 0",
            name="output_tokens_valid",
        ),
    )
