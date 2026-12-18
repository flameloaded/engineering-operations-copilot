from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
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
from app.modules.roles.enums import RoleAssignmentScope
from app.shared.constants import (
    ROLE_KEY_MAX_LENGTH,
    ROLE_KEY_PATTERN,
    ROLE_NAME_MAX_LENGTH,
)


class Role(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Represent a configurable role with an explicit assignment scope."""

    __tablename__ = "roles"

    __table_args__ = (
        CheckConstraint(
            f"key ~ '{ROLE_KEY_PATTERN}'",
            name="key_format",
        ),
        CheckConstraint(
            "name = btrim(name) AND length(name) > 0",
            name="name_not_blank",
        ),
        UniqueConstraint(
            "id",
            "assignment_scope",
        ),
    )

    key: Mapped[str] = mapped_column(
        String(ROLE_KEY_MAX_LENGTH),
        unique=True,
        nullable=False,
    )

    name: Mapped[str] = mapped_column(
        String(ROLE_NAME_MAX_LENGTH),
        nullable=False,
    )

    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    assignment_scope: Mapped[RoleAssignmentScope] = mapped_column(
        Enum(
            RoleAssignmentScope,
            name="assignment_scope",
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            values_callable=lambda members: [member.value for member in members],
        ),
        nullable=False,
    )

    is_system: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
    )


class UserRole(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Assign a role to a user globally or within a specific team."""

    __tablename__ = "user_roles"

    __table_args__ = (
        CheckConstraint(
            f"(assignment_scope = '{RoleAssignmentScope.GLOBAL.value}' "
            "AND team_id IS NULL) OR "
            f"(assignment_scope = '{RoleAssignmentScope.TEAM.value}' "
            "AND team_id IS NOT NULL)",
            name="scope_requires_team_context",
        ),
        ForeignKeyConstraint(
            ["role_id", "assignment_scope"],
            ["roles.id", "roles.assignment_scope"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["team_id", "user_id"],
            ["team_memberships.team_id", "team_memberships.user_id"],
            ondelete="RESTRICT",
            match="SIMPLE",
        ),
        UniqueConstraint(
            "user_id",
            "role_id",
            "team_id",
            postgresql_nulls_not_distinct=True,
        ),
        Index(None, "role_id"),
        Index(None, "team_id", "user_id"),
    )

    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "users.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    role_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        nullable=False,
    )

    team_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        nullable=True,
    )

    assignment_scope: Mapped[RoleAssignmentScope] = mapped_column(
        Enum(
            RoleAssignmentScope,
            name="assignment_scope",
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            values_callable=lambda members: [member.value for member in members],
        ),
        nullable=False,
    )


class RolePermission(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Associate a configurable role with an application permission."""

    __tablename__ = "role_permissions"

    __table_args__ = (
        UniqueConstraint(
            "role_id",
            "permission_id",
        ),
        Index(None, "permission_id"),
    )

    role_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "roles.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    permission_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "permissions.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
