from uuid import uuid4

import pytest
from sqlalchemy import ForeignKeyConstraint, UniqueConstraint
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from app.db.base import Base
from app.modules.permissions.models import Permission
from app.modules.roles.enums import RoleAssignmentScope
from app.modules.roles.models import Role, RolePermission, UserRole
from app.modules.teams.models import TeamMembership
from app.modules.users.models import User


def test_role_scope_unique_constraint() -> None:
    """Verify that roles support composite foreign key references."""

    constraints = {
        tuple(constraint.columns.keys())
        for constraint in Role.__table__.constraints
        if isinstance(constraint, UniqueConstraint)
    }

    assert ("id", "assignment_scope") in constraints


def test_user_role_table_configuration() -> None:
    """Verify the user-role table structure."""

    assert UserRole.__tablename__ == "user_roles"
    assert UserRole.__table__.metadata is Base.metadata

    columns = UserRole.__table__.c

    assert set(columns.keys()) == {
        "id",
        "user_id",
        "role_id",
        "team_id",
        "assignment_scope",
        "created_at",
        "updated_at",
    }

    assert columns.id.primary_key
    assert not columns.user_id.nullable
    assert not columns.role_id.nullable
    assert not columns.assignment_scope.nullable
    assert columns.team_id.nullable


def test_user_role_foreign_keys() -> None:
    """Verify that assignments reference valid users and role scopes."""

    constraints = {
        tuple(constraint.columns.keys()): constraint
        for constraint in UserRole.__table__.constraints
        if isinstance(constraint, ForeignKeyConstraint)
    }

    user_fk = constraints[("user_id",)]

    assert user_fk.elements[0].column is User.__table__.c.id
    assert user_fk.ondelete == "RESTRICT"

    role_fk = constraints[("role_id", "assignment_scope")]

    assert role_fk.elements[0].column is Role.__table__.c.id
    assert role_fk.elements[1].column is Role.__table__.c.assignment_scope
    assert role_fk.ondelete == "RESTRICT"


def test_user_role_membership_foreign_key() -> None:
    """Verify that team assignments require existing memberships."""

    constraint = next(
        constraint
        for constraint in UserRole.__table__.constraints
        if isinstance(constraint, ForeignKeyConstraint)
        and tuple(constraint.columns.keys()) == ("team_id", "user_id")
    )

    assert constraint.elements[0].column is TeamMembership.__table__.c.team_id

    assert constraint.elements[1].column is TeamMembership.__table__.c.user_id

    assert constraint.match == "SIMPLE"
    assert constraint.ondelete == "RESTRICT"


def test_user_role_unique_constraint() -> None:
    """Verify duplicate assignment prevention."""

    constraint = next(
        constraint
        for constraint in UserRole.__table__.constraints
        if isinstance(constraint, UniqueConstraint)
        and tuple(constraint.columns.keys()) == ("user_id", "role_id", "team_id")
    )

    assert constraint.dialect_options["postgresql"]["nulls_not_distinct"] is True


def test_user_role_indexes() -> None:
    """Verify indexes for role and membership lookups."""

    indexes = {tuple(index.columns.keys()) for index in UserRole.__table__.indexes}

    assert ("role_id",) in indexes
    assert ("team_id", "user_id") in indexes


def test_role_permission_table_configuration() -> None:
    """Verify the role-permission table structure."""

    assert RolePermission.__tablename__ == "role_permissions"
    assert RolePermission.__table__.metadata is Base.metadata

    columns = RolePermission.__table__.c

    assert set(columns.keys()) == {
        "id",
        "role_id",
        "permission_id",
        "created_at",
        "updated_at",
    }

    assert columns.id.primary_key
    assert not columns.role_id.nullable
    assert not columns.permission_id.nullable


def test_role_permission_foreign_keys() -> None:
    """Verify role and permission references."""

    columns = RolePermission.__table__.c

    role_fk = next(iter(columns.role_id.foreign_keys))
    permission_fk = next(iter(columns.permission_id.foreign_keys))

    assert role_fk.column is Role.__table__.c.id
    assert permission_fk.column is Permission.__table__.c.id

    assert role_fk.ondelete == "RESTRICT"
    assert permission_fk.ondelete == "RESTRICT"


def test_role_permission_unique_constraint_and_index() -> None:
    """Verify duplicate prevention and permission lookup indexing."""

    table = RolePermission.__table__

    constraints = {
        tuple(constraint.columns.keys())
        for constraint in table.constraints
        if isinstance(constraint, UniqueConstraint)
    }

    indexes = {tuple(index.columns.keys()) for index in table.indexes}

    assert ("role_id", "permission_id") in constraints
    assert ("permission_id",) in indexes


def test_assignment_postgresql_ddl() -> None:
    """Verify the generated PostgreSQL table definitions."""

    user_role_ddl = str(
        CreateTable(UserRole.__table__).compile(
            dialect=postgresql.dialect(),
        )
    )

    role_permission_ddl = str(
        CreateTable(RolePermission.__table__).compile(
            dialect=postgresql.dialect(),
        )
    )

    assert "CREATE TABLE user_roles" in user_role_ddl

    assert "ck_user_roles_scope_requires_team_context" in user_role_ddl

    assert "UNIQUE NULLS NOT DISTINCT (user_id, role_id, team_id)" in user_role_ddl

    assert "REFERENCES roles (id, assignment_scope)" in user_role_ddl

    assert "REFERENCES team_memberships (team_id, user_id)" in user_role_ddl

    assert "CREATE TABLE role_permissions" in role_permission_ddl

    assert "uq_role_permissions_role_id_permission_id" in role_permission_ddl


@pytest.mark.parametrize("scope", list(RoleAssignmentScope))
def test_user_role_object_creation(
    scope: RoleAssignmentScope,
) -> None:
    """Verify construction of global and team role assignments."""

    user_id = uuid4()
    role_id = uuid4()

    team_id = uuid4() if scope is RoleAssignmentScope.TEAM else None

    assignment = UserRole(
        user_id=user_id,
        role_id=role_id,
        team_id=team_id,
        assignment_scope=scope,
    )

    assert assignment.user_id == user_id
    assert assignment.role_id == role_id
    assert assignment.team_id == team_id
    assert assignment.assignment_scope is scope


def test_role_permission_object_creation() -> None:
    """Verify construction of a role-permission assignment."""

    role_id = uuid4()
    permission_id = uuid4()

    assignment = RolePermission(
        role_id=role_id,
        permission_id=permission_id,
    )

    assert assignment.role_id == role_id
    assert assignment.permission_id == permission_id
