from io import StringIO
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from app.db.base import Base
from app.db.model_registry import metadata

PROJECT_ROOT = Path(__file__).resolve().parents[2]

IAM_TABLES = {
    "users",
    "teams",
    "team_memberships",
    "roles",
    "permissions",
    "user_roles",
    "role_permissions",
}


def build_alembic_config(
    output_buffer: StringIO | None = None,
) -> Config:
    """Build an isolated Alembic configuration for testing."""

    config = Config(
        str(PROJECT_ROOT / "alembic.ini"),
        output_buffer=output_buffer,
    )

    config.attributes["configure_logging"] = False

    return config


def test_migration_revision_structure() -> None:
    """Verify the initial revision and linear migration history."""

    config = build_alembic_config()

    scripts = ScriptDirectory.from_config(config)

    baseline = scripts.get_revision("0001")
    iam_revision = scripts.get_revision("0002")

    assert baseline is not None
    assert baseline.revision == "0001"
    assert baseline.down_revision is None

    assert iam_revision is not None
    assert iam_revision.revision == "0002"
    assert iam_revision.down_revision == "0001"

    assert scripts.get_bases() == ["0001"]

    assert len(scripts.get_heads()) == 1


def test_registered_iam_models() -> None:
    """Verify registration of all persistent IAM models."""

    assert metadata is Base.metadata

    assert IAM_TABLES <= set(metadata.tables)


def test_offline_upgrade_sql_generation() -> None:
    """Verify baseline upgrade SQL without a database connection."""

    output = StringIO()

    config = build_alembic_config(output)

    command.upgrade(
        config,
        "0001",
        sql=True,
    )

    sql = output.getvalue()

    assert "CREATE TABLE alembic_version" in sql
    assert "INSERT INTO alembic_version" in sql
    assert "'0001'" in sql


def test_offline_downgrade_sql_generation() -> None:
    """Verify baseline downgrade SQL without a database connection."""

    output = StringIO()

    config = build_alembic_config(output)

    command.downgrade(
        config,
        "0001:base",
        sql=True,
    )

    sql = output.getvalue()

    assert "DELETE FROM alembic_version" in sql
    assert "'0001'" in sql


def test_iam_upgrade_sql_generation() -> None:
    """Verify IAM schema creation and important constraints."""

    output = StringIO()

    config = build_alembic_config(output)

    command.upgrade(
        config,
        "0001:0002",
        sql=True,
    )

    sql = output.getvalue()

    for table_name in IAM_TABLES:
        assert f"CREATE TABLE {table_name} (" in sql

    assert "UNIQUE NULLS NOT DISTINCT" in sql

    assert "REFERENCES roles (id, assignment_scope)" in sql

    assert "REFERENCES team_memberships (team_id, user_id)" in sql

    expected_checks = (
        "ck_users_account_status",
        "ck_users_active_requires_password",
        "ck_teams_team_status",
        "ck_team_memberships_membership_status",
        "ck_team_memberships_lead_requires_active_membership",
        "ck_roles_assignment_scope",
        "ck_permissions_code_format",
        "ck_user_roles_assignment_scope",
        "ck_user_roles_scope_requires_team_context",
    )

    for constraint_name in expected_checks:
        assert constraint_name in sql


def test_iam_downgrade_sql_generation() -> None:
    """Verify that the IAM migration can be reversed."""

    output = StringIO()

    config = build_alembic_config(output)

    command.downgrade(
        config,
        "0002:0001",
        sql=True,
    )

    sql = output.getvalue()

    for table_name in IAM_TABLES:
        assert f"DROP TABLE {table_name};" in sql
