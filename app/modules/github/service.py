import asyncio
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.modules.audit.service import record
from app.modules.auth.security import now
from app.modules.github.client import fetch_items
from app.modules.github.models import GitHubItem, GitHubRepository
from app.modules.github.repository import GitHubRepositoryRepository
from app.modules.github.schemas import RepositoryInput
from app.modules.permissions.policy import Principal
from app.modules.projects.service import ProjectService


class GitHubService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def register(
        self, actor: Principal, project_id: UUID, payload: RepositoryInput
    ) -> GitHubRepository:
        actor.require_admin()
        await ProjectService(self.session).get(
            actor, project_id, "github:manage", writable=True
        )
        repo = await GitHubRepositoryRepository(self.session).create(
            GitHubRepository(
                project_id=project_id,
                owner=payload.owner.lower(),
                name=payload.name.lower(),
            )
        )
        await record(self.session, actor.user_id, "github.register", repo.id)
        return repo

    async def get(
        self, actor: Principal, project_id: UUID, action: str = "github:read"
    ) -> GitHubRepository:
        await ProjectService(self.session).get(actor, project_id, action)
        repo = await self.session.scalar(
            select(GitHubRepository).where(GitHubRepository.project_id == project_id)
        )
        if repo is None:
            raise NotFoundError("No repository registered.")
        return repo

    async def sync(self, actor: Principal, project_id: UUID) -> int:
        actor.require_admin()
        repo = await self.get(actor, project_id, "github:manage")
        # Bounded, read-only manual sync. No webhook or write operations.
        items = await asyncio.to_thread(fetch_items, repo.owner, repo.name)
        for item in items:
            statement = insert(GitHubItem).values(
                repository_id=repo.id,
                number=item.number,
                kind="pull_request" if item.pull_request is not None else "issue",
                title=item.title,
                state=item.state,
                source_updated_at=item.updated_at,
            )
            await self.session.execute(
                statement.on_conflict_do_update(
                    index_elements=[
                        GitHubItem.repository_id,
                        GitHubItem.number,
                        GitHubItem.kind,
                    ],
                    set_={
                        "title": statement.excluded.title,
                        "state": statement.excluded.state,
                        "source_updated_at": statement.excluded.source_updated_at,
                        "updated_at": now(),
                    },
                    where=GitHubItem.source_updated_at
                    <= statement.excluded.source_updated_at,
                )
            )
        repo.last_synced_at = now()
        await record(self.session, actor.user_id, "github.sync", repo.id)
        return len(items)
