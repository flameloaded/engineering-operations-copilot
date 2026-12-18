from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repository import BaseRepository
from app.modules.auth.models import AuthSession


class AuthSessionRepository(BaseRepository[AuthSession]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(AuthSession, session)

    async def get_by_access_digest(self, value: str) -> AuthSession | None:
        result = await self.session.scalars(
            select(AuthSession).where(AuthSession.access_digest == value)
        )
        return result.one_or_none()

    async def get_by_refresh_digest(self, value: str) -> AuthSession | None:
        result = await self.session.scalars(
            select(AuthSession).where(AuthSession.refresh_digest == value)
        )
        return result.one_or_none()
