import re

import pytest
from sqlalchemy import Enum, String
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from app.db.base import Base
from app.modules.permissions.enums import PermissionScope
from app.modules.permissions.models import Permission
from app.modules.roles.enums import RoleAssignmentScope
from app.modules.roles.models import Role
from app.shared.constants import (
    PERMISSION_CODE_MAX_LENGTH,
    PERMISSION_CODE_PATTERN,
    ROLE_KEY_MAX_LENGTH,
    ROLE_KEY_PATTERN,
    ROLE_NAME_MAX_LENGTH,
)


def test_role_assignment_scope_values() -> None:
    assert {scope.value for scope in RoleAssignmentScope} == {"global", "team"}


def test_permission_scope_values() -> None:
    assert {scope.value for scope in PermissionScope} == {
        "global",
        "team",
        "assigned",
        "own",
    }


def test_role_table_configuration() -> None:
    assert Role.__tablename__ == "roles"
    assert Role.__table__.metadata is Base.metadata
    columns = Role.__table__.c
    assert set(columns.keys()) == {
        "id",
        "key",
        "name",
        "description",
        "assignment_scope",
        "is_system",
        "created_at",
        "updated_at",
    }
    assert columns.id.primary_key
    assert columns.key.unique and not columns.key.nullable
    assert isinstance(columns.key.type, String)
    assert columns.key.type.length == ROLE_KEY_MAX_LENGTH
    assert isinstance(columns.name.type, String)
    assert columns.name.type.length == ROLE_NAME_MAX_LENGTH
    assert not columns.name.nullable
    assert columns.description.nullable
    assert not columns.is_system.nullable
    assert columns.is_system.default is not None
    assert columns.is_system.default.arg is False
    assert columns.is_system.server_default is not None


def test_role_scope_configuration() -> None:
    column = Role.__table__.c.assignment_scope
    assert isinstance(column.type, Enum)
    assert column.type.enum_class is RoleAssignmentScope
    assert column.type.enums == [scope.value for scope in RoleAssignmentScope]
    assert column.type.create_constraint and column.type.validate_strings
    assert not column.type.native_enum
    assert not column.nullable
    assert column.default is None and column.server_default is None


def test_permission_table_configuration() -> None:
    assert Permission.__tablename__ == "permissions"
    assert Permission.__table__.metadata is Base.metadata
    columns = Permission.__table__.c
    assert set(columns.keys()) == {
        "id",
        "code",
        "description",
        "created_at",
        "updated_at",
    }
    assert columns.id.primary_key
    assert columns.code.unique and not columns.code.nullable
    assert isinstance(columns.code.type, String)
    assert columns.code.type.length == PERMISSION_CODE_MAX_LENGTH
    assert columns.description.nullable


def test_iam_postgresql_ddl() -> None:
    role_ddl = str(CreateTable(Role.__table__).compile(dialect=postgresql.dialect()))
    permission_ddl = str(
        CreateTable(Permission.__table__).compile(dialect=postgresql.dialect())
    )
    for name in (
        "pk_roles",
        "uq_roles_key",
        "ck_roles_key_format",
        "ck_roles_name_not_blank",
        "ck_roles_assignment_scope",
    ):
        assert name in role_ddl
    for name in (
        "pk_permissions",
        "uq_permissions_code",
        "ck_permissions_code_format",
    ):
        assert name in permission_ddl
    assert ROLE_KEY_PATTERN in role_ddl
    assert PERMISSION_CODE_PATTERN in permission_ddl
    assert "DEFAULT false" in role_ddl


@pytest.mark.parametrize("scope", list(PermissionScope))
def test_permission_scope_from_code(scope: PermissionScope) -> None:
    code = f"task:read:{scope.value}"
    assert re.fullmatch(PERMISSION_CODE_PATTERN, code)
    assert Permission(code=code).scope is scope


@pytest.mark.parametrize(
    "code",
    [
        "task:read",
        "task:read:department",
        "Task:read:team",
        "task::own",
        "task:read:team:extra",
    ],
)
def test_invalid_permission_codes(code: str) -> None:
    assert re.fullmatch(PERMISSION_CODE_PATTERN, code) is None


def test_invalid_permission_scope_property() -> None:
    with pytest.raises(ValueError):
        _ = Permission(code="task:read:department").scope


@pytest.mark.parametrize("key", ["engineering_manager", "team_lead", "admin2"])
def test_valid_role_keys(key: str) -> None:
    assert re.fullmatch(ROLE_KEY_PATTERN, key)


@pytest.mark.parametrize("key", ["Team Lead", "_admin", "admin-2", "admin_"])
def test_invalid_role_keys(key: str) -> None:
    assert re.fullmatch(ROLE_KEY_PATTERN, key) is None


def test_role_object_creation() -> None:
    role = Role(
        key="team_lead",
        name="Team Lead",
        assignment_scope=RoleAssignmentScope.TEAM,
        is_system=False,
    )
    assert role.key == "team_lead"
    assert role.name == "Team Lead"
    assert role.assignment_scope is RoleAssignmentScope.TEAM
    assert role.is_system is False
