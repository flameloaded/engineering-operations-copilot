from datetime import UTC, date, datetime
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.github.models import GitHubItem, GitHubRepository
from app.modules.permissions.policy import Principal
from app.modules.projects.service import ProjectService
from app.modules.tasks.models import Task


class ProjectSnapshot(BaseModel):
    project_id: UUID
    team_id: UUID
    generated_at: datetime
    total_tasks: int
    completed_tasks: int
    blocked_tasks: int
    overdue_tasks: int
    open_issues: int | None
    open_pull_requests: int | None
    github_last_synced_at: datetime | None
    completion_percent: float


class IntelligenceService:
    """Authorised aggregate facts for future AI, not employee scoring."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def snapshot(self, actor: Principal, project_id: UUID) -> ProjectSnapshot:
        project = await ProjectService(self.session).get(
            actor, project_id, "report:read"
        )
        actor.require("task:read", team_id=project.team_id)
        rows = await self.session.execute(
            select(Task.status, func.count())
            .where(Task.project_id == project_id)
            .group_by(Task.status)
        )
        counts = {status: count for status, count in rows}
        total = sum(counts.values())
        done = counts.get("done", 0)
        overdue = await self.session.scalar(
            select(func.count())
            .select_from(Task)
            .where(
                Task.project_id == project_id,
                Task.status != "done",
                Task.due_date < date.today(),
            )
        )
        issues = prs = None
        synced_at = None
        if actor.allows("github:read", team_id=project.team_id):
            repo = await self.session.scalar(
                select(GitHubRepository).where(
                    GitHubRepository.project_id == project_id
                )
            )
            if repo and repo.last_synced_at:
                synced_at = repo.last_synced_at
                github_rows = await self.session.execute(
                    select(GitHubItem.kind, func.count())
                    .where(
                        GitHubItem.repository_id == repo.id, GitHubItem.state == "open"
                    )
                    .group_by(GitHubItem.kind)
                )
                github_counts = dict(github_rows.tuples().all())
                issues, prs = (
                    github_counts.get("issue", 0),
                    github_counts.get("pull_request", 0),
                )
        return ProjectSnapshot(
            project_id=project.id,
            team_id=project.team_id,
            generated_at=datetime.now(UTC),
            total_tasks=total,
            completed_tasks=done,
            blocked_tasks=counts.get("blocked", 0),
            overdue_tasks=overdue or 0,
            open_issues=issues,
            open_pull_requests=prs,
            github_last_synced_at=synced_at,
            completion_percent=round(done / total * 100, 2) if total else 0.0,
        )
