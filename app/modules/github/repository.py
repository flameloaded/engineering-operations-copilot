from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repository import BaseRepository
from app.modules.github.models import GitHubRepository


class GitHubRepositoryRepository(BaseRepository[GitHubRepository]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(GitHubRepository, session)
