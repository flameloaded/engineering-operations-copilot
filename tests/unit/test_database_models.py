from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    MetaData,
    String,
    Uuid,
)
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.schema import CreateTable

from app.db.base import NAMING_CONVENTION, Base
from app.db.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class ProbeBase(Base):
    """Isolate temporary test models from application metadata."""

    __abstract__ = True

    metadata = MetaData(
        naming_convention=NAMING_CONVENTION,
    )


class ProjectProbe(
    UUIDPrimaryKeyMixin,
    TimestampMixin,
    ProbeBase,
):
    """Temporary project model for testing ORM mappings."""

    __tablename__ = "project_probe"

    __table_args__ = (
        CheckConstraint(
            "length(name) > 0",
            name="name_not_empty",
        ),
    )

    name: Mapped[str] = mapped_column(
        String(100),
        unique=True,
    )


class TaskProbe(
    UUIDPrimaryKeyMixin,
    TimestampMixin,
    ProbeBase,
):
    """Temporary task model for testing database constraints."""

    __tablename__ = "task_probe"

    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("project_probe.id"),
        index=True,
    )


def test_base_naming_convention() -> None:
    """Verify shared metadata and isolation of test tables."""

    assert Base.metadata.naming_convention == NAMING_CONVENTION

    assert ProjectProbe.__table__.metadata is ProbeBase.metadata

    assert TaskProbe.__table__.metadata is ProbeBase.metadata

    assert "project_probe" not in Base.metadata.tables
    assert "task_probe" not in Base.metadata.tables


def test_uuid_primary_key() -> None:
    """Verify UUID primary key configuration."""

    column = ProjectProbe.__table__.c.id

    assert column.primary_key
    assert not column.nullable

    assert isinstance(column.type, Uuid)
    assert column.type.as_uuid

    assert column.default is not None
    assert column.default.is_callable

    assert column.server_default is not None


def test_timestamp_columns() -> None:
    """Verify timestamp types and default expressions."""

    columns = ProjectProbe.__table__.c

    for column in (
        columns.created_at,
        columns.updated_at,
    ):
        assert isinstance(column.type, DateTime)
        assert column.type.timezone
        assert not column.nullable

        assert column.server_default is not None

    assert columns.created_at.onupdate is None

    assert columns.updated_at.onupdate is not None


def test_constraint_and_index_names() -> None:
    """Verify predictable database constraint names."""

    project_table = ProjectProbe.__table__
    task_table = TaskProbe.__table__

    project_constraints = {constraint.name for constraint in project_table.constraints}

    task_constraints = {constraint.name for constraint in task_table.constraints}

    assert {
        "pk_project_probe",
        "uq_project_probe_name",
        "ck_project_probe_name_not_empty",
    } <= project_constraints

    assert {
        "pk_task_probe",
        "fk_task_probe_project_id_project_probe",
    } <= task_constraints

    assert {index.name for index in task_table.indexes} == {
        "ix_task_probe_project_id",
    }


def test_postgresql_ddl() -> None:
    """Verify PostgreSQL-compatible SQL schema generation."""

    ddl = str(
        CreateTable(
            ProjectProbe.__table__,
        ).compile(
            dialect=postgresql.dialect(),
        )
    )

    assert "UUID" in ddl
    assert "gen_random_uuid()" in ddl
    assert "TIMESTAMP WITH TIME ZONE" in ddl
    assert "DEFAULT now()" in ddl

    assert "CONSTRAINT pk_project_probe PRIMARY KEY" in ddl


def test_mixins_create_independent_columns() -> None:
    """Verify that inherited columns belong to separate tables."""

    for name in (
        "id",
        "created_at",
        "updated_at",
    ):
        assert ProjectProbe.__table__.c[name] is not TaskProbe.__table__.c[name]
