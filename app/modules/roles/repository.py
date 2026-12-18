from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repository import BaseRepository
from app.modules.roles.models import Role


class RoleRepository(BaseRepository[Role]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(Role, session)

    async def get_by_key(self, value: str) -> Role | None:
        result = await self.session.scalars(select(Role).where(Role.key == value))
        return result.one_or_none()
