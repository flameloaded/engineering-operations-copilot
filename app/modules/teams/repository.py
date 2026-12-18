from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repository import BaseRepository
from app.modules.teams.models import Team


class TeamRepository(BaseRepository[Team]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(Team, session)

    async def get_by_slug(self, value: str) -> Team | None:
        result = await self.session.scalars(select(Team).where(Team.slug == value))
        return result.one_or_none()
