import asyncio
from collections.abc import Iterator
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from sqlalchemy import MetaData, String
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import NAMING_CONVENTION, Base
from app.db.mixins import UUIDPrimaryKeyMixin
from app.db.repository import BaseRepository


class RepositoryProbeBase(Base):
    """Isolate repository test models from application metadata."""

    __abstract__ = True

    metadata = MetaData(
        naming_convention=NAMING_CONVENTION,
    )


class RepositoryProbe(
    UUIDPrimaryKeyMixin,
    RepositoryProbeBase,
):
    """Temporary ORM model used for repository tests."""

    __tablename__ = "repository_probe"

    name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )


@pytest.fixture
def mock_session() -> Iterator[MagicMock]:
    """Provide a simulated asynchronous database session."""

    session = MagicMock(spec=AsyncSession)

    session.__contains__.return_value = True

    yield session

    session.commit.assert_not_awaited()
    session.rollback.assert_not_awaited()


@pytest.fixture
def repository(
    mock_session: MagicMock,
) -> BaseRepository[RepositoryProbe]:
    """Provide a repository using the simulated session."""

    return BaseRepository(
        RepositoryProbe,
        mock_session,
    )


def test_get_by_id_found(
    repository: BaseRepository[RepositoryProbe],
    mock_session: MagicMock,
) -> None:
    """Return the matching database entity."""

    entity = RepositoryProbe(
        id=uuid4(),
        name="Engineering Project",
    )

    mock_session.get.return_value = entity

    result = asyncio.run(repository.get_by_id(entity.id))

    assert result is entity

    mock_session.get.assert_awaited_once_with(
        RepositoryProbe,
        entity.id,
    )


def test_get_by_id_not_found(
    repository: BaseRepository[RepositoryProbe],
    mock_session: MagicMock,
) -> None:
    """Return None when a record does not exist."""

    mock_session.get.return_value = None

    result = asyncio.run(repository.get_by_id(uuid4()))

    assert result is None


def test_list_all_with_pagination(
    repository: BaseRepository[RepositoryProbe],
    mock_session: MagicMock,
) -> None:
    """Verify record retrieval and pagination SQL."""

    entities = [
        RepositoryProbe(
            id=uuid4(),
            name="Project One",
        ),
        RepositoryProbe(
            id=uuid4(),
            name="Project Two",
        ),
    ]

    mock_result = MagicMock()

    mock_result.all.return_value = entities

    mock_session.scalars.return_value = mock_result
    result = asyncio.run(
        repository.list_all(
            offset=20,
            limit=10,
        )
    )

    assert result == entities

    mock_session.scalars.assert_awaited_once()

    statement = mock_session.scalars.await_args.args[0]

    sql = str(
        statement.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={
                "literal_binds": True,
            },
        )
    )

    assert "ORDER BY repository_probe.id" in sql
    assert "LIMIT 10" in sql
    assert "OFFSET 20" in sql


@pytest.mark.parametrize(
    ("offset", "limit"),
    [
        (-1, 10),
        (0, 0),
        (0, -1),
        (0, 101),
    ],
)
def test_invalid_pagination(
    repository: BaseRepository[RepositoryProbe],
    mock_session: MagicMock,
    offset: int,
    limit: int,
) -> None:
    """Reject invalid pagination before querying PostgreSQL."""

    with pytest.raises(ValueError):
        asyncio.run(
            repository.list_all(
                offset=offset,
                limit=limit,
            )
        )

    mock_session.scalars.assert_not_awaited()


def test_create_entity(
    repository: BaseRepository[RepositoryProbe],
    mock_session: MagicMock,
) -> None:
    """Register and flush a new entity."""

    entity = RepositoryProbe(
        name="New Project",
    )

    result = asyncio.run(repository.create(entity))

    assert result is entity

    mock_session.add.assert_called_once_with(
        entity,
    )

    mock_session.flush.assert_awaited_once()


def test_update_entity(
    repository: BaseRepository[RepositoryProbe],
    mock_session: MagicMock,
) -> None:
    """Flush an attached entity after modification."""

    entity = RepositoryProbe(
        id=uuid4(),
        name="Original Name",
    )

    entity.name = "Updated Name"

    result = asyncio.run(repository.update(entity))

    assert result is entity
    assert result.name == "Updated Name"

    mock_session.flush.assert_awaited_once()


def test_update_unattached_entity(
    repository: BaseRepository[RepositoryProbe],
    mock_session: MagicMock,
) -> None:
    """Reject updates to entities outside the current session."""

    entity = RepositoryProbe(
        id=uuid4(),
        name="Unattached Project",
    )

    mock_session.__contains__.return_value = False

    with pytest.raises(
        ValueError,
        match="Entity must belong",
    ):
        asyncio.run(repository.update(entity))

    mock_session.flush.assert_not_awaited()


def test_delete_entity(
    repository: BaseRepository[RepositoryProbe],
    mock_session: MagicMock,
) -> None:
    """Mark an attached entity for deletion and flush."""

    entity = RepositoryProbe(
        id=uuid4(),
        name="Project To Delete",
    )

    asyncio.run(repository.delete(entity))

    mock_session.delete.assert_awaited_once_with(
        entity,
    )

    mock_session.flush.assert_awaited_once()


def test_delete_unattached_entity(
    repository: BaseRepository[RepositoryProbe],
    mock_session: MagicMock,
) -> None:
    """Reject deletion of entities outside the current session."""

    entity = RepositoryProbe(
        id=uuid4(),
        name="Unattached Project",
    )

    mock_session.__contains__.return_value = False

    with pytest.raises(
        ValueError,
        match="Entity must belong",
    ):
        asyncio.run(repository.delete(entity))

    mock_session.delete.assert_not_awaited()
    mock_session.flush.assert_not_awaited()


def test_create_propagates_database_failure(
    repository: BaseRepository[RepositoryProbe],
    mock_session: MagicMock,
) -> None:
    """Allow the transaction owner to handle database failures."""

    entity = RepositoryProbe(
        name="Failed Project",
    )

    mock_session.flush.side_effect = SQLAlchemyError("Simulated database failure")

    with pytest.raises(
        SQLAlchemyError,
        match="Simulated database failure",
    ):
        asyncio.run(repository.create(entity))
