from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, NotFoundError
from app.modules.audit.service import record
from app.modules.permissions.policy import Principal
from app.modules.projects.models import Project, Sprint
from app.modules.projects.repository import ProjectRepository
from app.modules.projects.schemas import ProjectCreate, SprintCreate
from app.modules.teams.enums import TeamStatus
from app.modules.teams.models import Team


class ProjectService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repository = ProjectRepository(session)

    async def get(
        self,
        actor: Principal,
        project_id: UUID,
        action: str = "project:read",
        *,
        writable: bool = False,
        lock: bool = False,
    ) -> Project:
        query = select(Project).where(Project.id == project_id)
        if writable or lock:
            query = query.with_for_update()
        project = await self.session.scalar(query)
        if project is None:
            raise NotFoundError()
        actor.require(action, team_id=project.team_id)
        if writable:
            team = await self.session.get(Team, project.team_id)
            if (
                project.status != "active"
                or team is None
                or team.status != TeamStatus.ACTIVE
            ):
                raise BadRequestError("Project and team must be active.")
        return project

    async def list(self, actor: Principal, offset: int, limit: int) -> list[Project]:
        query = select(Project)
        if not actor.allows("project:read"):
            query = query.where(
                Project.team_id.in_(
                    [
                        team
                        for team in actor.memberships
                        if actor.allows("project:read", team_id=team)
                    ]
                )
            )
        return list(
            (
                await self.session.scalars(
                    query.order_by(Project.id).offset(offset).limit(limit)
                )
            ).all()
        )

    async def create(self, actor: Principal, payload: ProjectCreate) -> Project:
        actor.require("project:manage", team_id=payload.team_id)
        team = await self.session.get(Team, payload.team_id)
        if team is None or team.status != TeamStatus.ACTIVE:
            raise BadRequestError("An active team is required.")
        project = await self.repository.create(Project(**payload.model_dump()))
        await record(self.session, actor.user_id, "project.create", project.id)
        return project

    async def create_sprint(
        self, actor: Principal, project_id: UUID, payload: SprintCreate
    ) -> Sprint:
        await self.get(actor, project_id, "project:manage", writable=True)
        if payload.ends_on < payload.starts_on:
            raise BadRequestError("Invalid sprint dates.")
        sprint = Sprint(project_id=project_id, **payload.model_dump())
        self.session.add(sprint)
        await self.session.flush()
        await record(self.session, actor.user_id, "sprint.create", sprint.id)
        return sprint
