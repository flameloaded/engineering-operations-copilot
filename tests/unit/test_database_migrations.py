from io import StringIO
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

PROJECT_ROOT = Path(__file__).resolve().parents[2]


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

    revision = scripts.get_revision("0001")

    assert revision is not None
    assert revision.revision == "0001"
    assert revision.down_revision is None

    assert scripts.get_bases() == ["0001"]

    assert len(scripts.get_heads()) == 1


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
