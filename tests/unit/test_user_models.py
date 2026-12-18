from sqlalchemy import Enum, String, Text
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from app.db.base import Base
from app.modules.users.enums import UserStatus
from app.modules.users.models import User
from app.shared.constants import (
    USER_DISPLAY_NAME_MAX_LENGTH,
    USER_EMAIL_MAX_LENGTH,
)


def test_shared_user_limits() -> None:
    assert USER_EMAIL_MAX_LENGTH == 254
    assert USER_DISPLAY_NAME_MAX_LENGTH == 150


def test_user_status_values() -> None:
    assert {status.value for status in UserStatus} == {
        "pending",
        "active",
        "suspended",
        "deactivated",
    }


def test_user_table_configuration() -> None:
    assert User.__tablename__ == "users"

    assert User.__table__.metadata is Base.metadata

    assert set(User.__table__.columns.keys()) == {
        "id",
        "email",
        "display_name",
        "password_hash",
        "status",
        "is_system_only",
        "created_at",
        "updated_at",
    }


def test_user_inherited_columns() -> None:
    columns = User.__table__.c

    assert columns.id.primary_key
    assert not columns.id.nullable
    assert columns.id.server_default is not None

    assert not columns.created_at.nullable
    assert not columns.updated_at.nullable

    assert columns.created_at.server_default is not None
    assert columns.updated_at.server_default is not None


def test_user_email_configuration() -> None:
    column = User.__table__.c.email

    assert column.unique
    assert not column.nullable

    assert isinstance(column.type, String)

    assert column.type.length == USER_EMAIL_MAX_LENGTH


def test_optional_user_fields() -> None:
    columns = User.__table__.c

    assert columns.display_name.nullable

    assert isinstance(
        columns.display_name.type,
        String,
    )

    assert columns.display_name.type.length == USER_DISPLAY_NAME_MAX_LENGTH

    assert columns.password_hash.nullable

    assert isinstance(
        columns.password_hash.type,
        Text,
    )


def test_user_status_configuration() -> None:
    column = User.__table__.c.status

    assert not column.nullable
    assert isinstance(column.type, Enum)

    assert column.type.enum_class is UserStatus

    assert not column.type.native_enum
    assert column.type.create_constraint
    assert column.type.validate_strings

    assert column.type.enums == [status.value for status in UserStatus]

    assert column.default is not None
    assert column.default.arg is UserStatus.PENDING

    assert column.server_default is not None

    assert column.server_default.arg == UserStatus.PENDING.value


def test_system_only_configuration() -> None:
    column = User.__table__.c.is_system_only

    assert not column.nullable

    assert column.default is not None
    assert column.default.arg is False

    assert column.server_default is not None


def test_user_constraint_names() -> None:
    constraints = {constraint.name for constraint in User.__table__.constraints}

    assert {
        "pk_users",
        "uq_users_email",
        "ck_users_email_canonical",
        "ck_users_active_requires_password",
        "ck_users_account_status",
    } <= constraints


def test_user_postgresql_ddl() -> None:
    ddl = str(
        CreateTable(
            User.__table__,
        ).compile(
            dialect=postgresql.dialect(),
        )
    )

    assert "CREATE TABLE users" in ddl
    assert "UUID" in ddl

    assert f"VARCHAR({USER_EMAIL_MAX_LENGTH})" in ddl

    assert "TIMESTAMP WITH TIME ZONE" in ddl

    assert "DEFAULT 'pending'" in ddl
    assert "DEFAULT false" in ddl

    assert "CONSTRAINT uq_users_email UNIQUE" in ddl

    assert "email = lower(btrim(email))" in ddl

    assert "status <> 'active' OR" in ddl

    assert "password_hash IS NOT NULL" in ddl

    assert "ck_users_account_status" in ddl


def test_user_object_creation() -> None:
    user = User(
        email="engineer@example.com",
        display_name="Example Engineer",
        password_hash=None,
        status=UserStatus.PENDING,
        is_system_only=False,
    )

    assert user.email == "engineer@example.com"

    assert user.display_name == "Example Engineer"

    assert user.password_hash is None

    assert user.status is UserStatus.PENDING

    assert user.is_system_only is False
