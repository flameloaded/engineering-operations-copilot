from uuid import uuid4

from sqlalchemy import Enum, String, UniqueConstraint
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

from app.db.base import Base
from app.modules.teams.enums import TeamMembershipStatus, TeamStatus
from app.modules.teams.models import Team, TeamMembership
from app.modules.users.models import User
from app.shared.constants import (
    TEAM_NAME_MAX_LENGTH,
    TEAM_SLUG_MAX_LENGTH,
    TEAM_SLUG_PATTERN,
)


def test_team_status_values() -> None:
    """Verify supported team and membership statuses."""

    assert {status.value for status in TeamStatus} == {
        "active",
        "archived",
    }

    assert {status.value for status in TeamMembershipStatus} == {
        "active",
        "inactive",
    }


def test_team_table_configuration() -> None:
    """Verify the team table and shared metadata."""

    assert Team.__tablename__ == "teams"

    assert Team.__table__.metadata is Base.metadata

    assert set(Team.__table__.columns.keys()) == {
        "id",
        "name",
        "slug",
        "description",
        "status",
        "created_at",
        "updated_at",
    }


def test_team_column_configuration() -> None:
    """Verify team field types and constraints."""

    columns = Team.__table__.c

    assert columns.id.primary_key

    assert not columns.name.nullable
    assert isinstance(columns.name.type, String)
    assert columns.name.type.length == TEAM_NAME_MAX_LENGTH

    assert not columns.slug.nullable
    assert columns.slug.unique

    assert isinstance(columns.slug.type, String)
    assert columns.slug.type.length == TEAM_SLUG_MAX_LENGTH

    assert columns.description.nullable


def test_team_status_configuration() -> None:
    """Verify the team lifecycle mapping and defaults."""

    column = Team.__table__.c.status

    assert not column.nullable

    assert isinstance(column.type, Enum)
    assert column.type.enum_class is TeamStatus

    assert not column.type.native_enum
    assert column.type.create_constraint
    assert column.type.validate_strings

    assert column.type.enums == [status.value for status in TeamStatus]

    assert column.default is not None
    assert column.default.arg is TeamStatus.ACTIVE

    assert column.server_default is not None
    assert column.server_default.arg == TeamStatus.ACTIVE.value


def test_team_membership_table_configuration() -> None:
    """Verify team membership fields and metadata."""

    assert TeamMembership.__tablename__ == "team_memberships"

    assert TeamMembership.__table__.metadata is Base.metadata

    assert set(TeamMembership.__table__.columns.keys()) == {
        "id",
        "user_id",
        "team_id",
        "status",
        "is_lead",
        "created_at",
        "updated_at",
    }

    columns = TeamMembership.__table__.c

    assert columns.id.primary_key
    assert not columns.user_id.nullable
    assert not columns.team_id.nullable

    assert not columns.created_at.nullable
    assert not columns.updated_at.nullable


def test_team_membership_foreign_keys() -> None:
    """Verify membership references valid users and teams."""

    columns = TeamMembership.__table__.c

    user_fk = next(iter(columns.user_id.foreign_keys))
    team_fk = next(iter(columns.team_id.foreign_keys))

    assert user_fk.column is User.__table__.c.id
    assert team_fk.column is Team.__table__.c.id

    assert user_fk.ondelete == "RESTRICT"
    assert team_fk.ondelete == "RESTRICT"


def test_team_membership_unique_constraint_and_index() -> None:
    """Verify membership uniqueness and lookup indexes."""

    table = TeamMembership.__table__

    unique_constraints = {
        tuple(constraint.columns.keys())
        for constraint in table.constraints
        if isinstance(constraint, UniqueConstraint)
    }

    assert ("team_id", "user_id") in unique_constraints

    indexes = {tuple(index.columns.keys()) for index in table.indexes}

    assert ("user_id", "status") in indexes

    index = next(
        index
        for index in table.indexes
        if tuple(index.columns.keys()) == ("user_id", "status")
    )

    ddl = str(
        CreateIndex(index).compile(
            dialect=postgresql.dialect(),
        )
    )

    assert "ix_team_memberships_user_id_status" in ddl


def test_team_membership_defaults() -> None:
    """Verify membership status and leadership defaults."""

    columns = TeamMembership.__table__.c

    assert not columns.status.nullable

    assert isinstance(columns.status.type, Enum)

    assert columns.status.type.enum_class is TeamMembershipStatus

    assert not columns.status.type.native_enum
    assert columns.status.type.create_constraint
    assert columns.status.type.validate_strings

    assert columns.status.type.enums == [
        status.value for status in TeamMembershipStatus
    ]

    assert columns.status.default is not None

    assert columns.status.default.arg is TeamMembershipStatus.ACTIVE

    assert columns.status.server_default is not None

    assert columns.status.server_default.arg == TeamMembershipStatus.ACTIVE.value

    assert not columns.is_lead.nullable

    assert columns.is_lead.default is not None
    assert columns.is_lead.default.arg is False

    assert columns.is_lead.server_default is not None


def test_team_postgresql_ddl() -> None:
    """Verify PostgreSQL-compatible team table definitions."""

    team_ddl = str(
        CreateTable(Team.__table__).compile(
            dialect=postgresql.dialect(),
        )
    )

    membership_ddl = str(
        CreateTable(TeamMembership.__table__).compile(
            dialect=postgresql.dialect(),
        )
    )

    assert "CREATE TABLE teams" in team_ddl

    assert f"VARCHAR({TEAM_NAME_MAX_LENGTH})" in team_ddl
    assert f"VARCHAR({TEAM_SLUG_MAX_LENGTH})" in team_ddl

    assert "pk_teams" in team_ddl
    assert "uq_teams_slug" in team_ddl

    assert "ck_teams_name_not_blank" in team_ddl
    assert "ck_teams_slug_format" in team_ddl
    assert TEAM_SLUG_PATTERN in team_ddl

    assert "ck_teams_team_status" in team_ddl

    assert "CREATE TABLE team_memberships" in membership_ddl

    assert "pk_team_memberships" in membership_ddl

    assert "uq_team_memberships_team_id_user_id" in membership_ddl

    assert "ck_team_memberships_membership_status" in membership_ddl

    assert "ck_team_memberships_lead_requires_active_membership" in membership_ddl

    assert "REFERENCES users (id)" in membership_ddl
    assert "REFERENCES teams (id)" in membership_ddl

    assert "ON DELETE RESTRICT" in membership_ddl

    assert "DEFAULT false" in membership_ddl


def test_team_and_membership_object_creation() -> None:
    """Verify construction of teams and membership objects."""

    team_id = uuid4()
    user_id = uuid4()

    team = Team(
        id=team_id,
        name="Backend Engineering",
        slug="backend-engineering",
        description="Responsible for backend systems.",
        status=TeamStatus.ACTIVE,
    )

    membership = TeamMembership(
        user_id=user_id,
        team_id=team_id,
        status=TeamMembershipStatus.ACTIVE,
        is_lead=True,
    )

    assert team.id == team_id

    assert team.name == "Backend Engineering"
    assert team.slug == "backend-engineering"

    assert team.status is TeamStatus.ACTIVE

    assert membership.user_id == user_id
    assert membership.team_id == team.id

    assert membership.status is TeamMembershipStatus.ACTIVE

    assert membership.is_lead is True
