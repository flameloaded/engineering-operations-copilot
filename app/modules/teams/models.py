from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Enum,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.mixins import TimestampMixin, UUIDPrimaryKeyMixin
from app.modules.teams.enums import TeamMembershipStatus, TeamStatus
from app.shared.constants import (
    TEAM_NAME_MAX_LENGTH,
    TEAM_SLUG_MAX_LENGTH,
    TEAM_SLUG_PATTERN,
)


class Team(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Represent an engineering team."""

    __tablename__ = "teams"

    __table_args__ = (
        CheckConstraint(
            "name = btrim(name) AND length(name) > 0",
            name="name_not_blank",
        ),
        CheckConstraint(
            f"slug ~ '{TEAM_SLUG_PATTERN}'",
            name="slug_format",
        ),
    )

    name: Mapped[str] = mapped_column(
        String(TEAM_NAME_MAX_LENGTH),
        nullable=False,
    )

    slug: Mapped[str] = mapped_column(
        String(TEAM_SLUG_MAX_LENGTH),
        unique=True,
        nullable=False,
    )

    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    status: Mapped[TeamStatus] = mapped_column(
        Enum(
            TeamStatus,
            name="team_status",
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            values_callable=lambda members: [member.value for member in members],
        ),
        nullable=False,
        default=TeamStatus.ACTIVE,
        server_default=TeamStatus.ACTIVE.value,
    )


class TeamMembership(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Associate a user with an engineering team."""

    __tablename__ = "team_memberships"

    __table_args__ = (
        UniqueConstraint(
            "team_id",
            "user_id",
        ),
        Index(
            None,
            "user_id",
            "status",
        ),
        CheckConstraint(
            f"status = '{TeamMembershipStatus.ACTIVE.value}' OR NOT is_lead",
            name="lead_requires_active_membership",
        ),
    )

    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "users.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    team_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "teams.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    status: Mapped[TeamMembershipStatus] = mapped_column(
        Enum(
            TeamMembershipStatus,
            name="membership_status",
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            values_callable=lambda members: [member.value for member in members],
        ),
        nullable=False,
        default=TeamMembershipStatus.ACTIVE,
        server_default=TeamMembershipStatus.ACTIVE.value,
    )

    is_lead: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
    )
