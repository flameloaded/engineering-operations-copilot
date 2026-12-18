from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.shared.constants import AI_GENERATION_MAX_REQUESTS


class AIGenerationState(Base):
    """Represent shared AI generation limits for one user."""

    __tablename__ = "ai_generation_states"

    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "users.id",
            ondelete="CASCADE",
        ),
        primary_key=True,
    )

    attempts: Mapped[list[datetime]] = mapped_column(
        ARRAY(DateTime(timezone=True)),
        nullable=False,
        server_default=text("'{}'::timestamptz[]"),
    )

    lease_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        nullable=True,
    )

    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    __table_args__ = (
        CheckConstraint(
            f"cardinality(attempts) <= {AI_GENERATION_MAX_REQUESTS}",
            name="attempts_valid",
        ),
        CheckConstraint(
            "array_position(attempts, NULL) IS NULL",
            name="attempts_not_null",
        ),
        CheckConstraint(
            "(lease_id IS NULL AND lease_expires_at IS NULL) "
            "OR "
            "(lease_id IS NOT NULL AND lease_expires_at IS NOT NULL)",
            name="lease_pair_valid",
        ),
    )
