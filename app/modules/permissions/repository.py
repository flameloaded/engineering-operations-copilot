from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repository import BaseRepository
from app.modules.permissions.models import Permission


class PermissionRepository(BaseRepository[Permission]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(Permission, session)

    async def get_by_code(self, value: str) -> Permission | None:
        result = await self.session.scalars(
            select(Permission).where(Permission.code == value)
        )
        return result.one_or_none()
