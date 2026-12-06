from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.mixins import UUIDPrimaryKeyMixin


class BaseRepository[ModelT: UUIDPrimaryKeyMixin]:
    """Provide reusable CRUD operations for UUID-based ORM models."""

    def __init__(
        self,
        model: type[ModelT],
        session: AsyncSession,
    ) -> None:
        self.model = model
        self.session = session

    async def get_by_id(
        self,
        record_id: UUID,
    ) -> ModelT | None:
        """Retrieve a record by its primary key."""

        return await self.session.get(
            self.model,
            record_id,
        )

    async def list_all(
        self,
        *,
        offset: int = 0,
        limit: int = 100,
    ) -> list[ModelT]:
        """Retrieve records using deterministic pagination."""

        if offset < 0:
            raise ValueError("Offset must not be negative.")

        if not 1 <= limit <= 100:
            raise ValueError("Limit must be between 1 and 100.")

        statement = (
            select(self.model).order_by(self.model.id).offset(offset).limit(limit)
        )

        result = await self.session.scalars(statement)

        return list(result.all())

    async def create(
        self,
        entity: ModelT,
    ) -> ModelT:
        """Add and flush a new entity without committing."""

        self.session.add(entity)

        await self.session.flush()

        return entity

    async def update(
        self,
        entity: ModelT,
    ) -> ModelT:
        """Flush modifications to an attached entity."""

        if entity not in self.session:
            raise ValueError("Entity must belong to the current session.")

        await self.session.flush()

        return entity

    async def delete(
        self,
        entity: ModelT,
    ) -> None:
        """Delete an attached entity without committing."""

        if entity not in self.session:
            raise ValueError("Entity must belong to the current session.")

        await self.session.delete(entity)

        await self.session.flush()
