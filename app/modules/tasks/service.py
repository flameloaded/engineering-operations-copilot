from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, NotFoundError
from app.modules.audit.service import record
from app.modules.permissions.policy import Principal
from app.modules.projects.models import Project, Sprint
from app.modules.projects.service import ProjectService
from app.modules.tasks.models import Task, TaskDependency
from app.modules.tasks.repository import TaskRepository
from app.modules.tasks.schemas import TaskCreate
from app.modules.teams.enums import TeamMembershipStatus, TeamStatus
from app.modules.teams.models import Team, TeamMembership
from app.modules.users.enums import UserStatus
from app.modules.users.models import User


def creates_cycle(edges: list[tuple[UUID, UUID]], task: UUID, dependency: UUID) -> bool:
    if task == dependency:
        return True
    visited: set[UUID] = set()
    pending = [dependency]
    graph: dict[UUID, list[UUID]] = {}
    for source, target in edges:
        graph.setdefault(source, []).append(target)
    while pending:
        current = pending.pop()
        if current == task:
            return True
        if current not in visited:
            visited.add(current)
            pending.extend(graph.get(current, []))
    return False


class TaskService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repository = TaskRepository(session)

    async def verify_assignee(self, project: Project, user_id: UUID | None) -> None:
        if user_id is None:
            return
        membership = await self.session.scalar(
            select(TeamMembership.id)
            .join(User, User.id == TeamMembership.user_id)
            .where(
                TeamMembership.team_id == project.team_id,
                TeamMembership.user_id == user_id,
                TeamMembership.status == TeamMembershipStatus.ACTIVE,
                User.status == UserStatus.ACTIVE,
            )
        )
        if membership is None:
            raise BadRequestError("Assignee must be an active team member.")

    async def create(
        self, actor: Principal, project_id: UUID, payload: TaskCreate
    ) -> Task:
        project = await ProjectService(self.session).get(
            actor, project_id, "task:manage", writable=True
        )
        await self.verify_assignee(project, payload.assignee_id)
        if payload.sprint_id is not None:
            sprint = await self.session.get(Sprint, payload.sprint_id)
            if sprint is None or sprint.project_id != project_id:
                raise BadRequestError("Sprint must belong to the project.")
        task = await self.repository.create(
            Task(project_id=project_id, **payload.model_dump())
        )
        await record(self.session, actor.user_id, "task.create", task.id)
        return task

    async def get(self, task_id: UUID) -> Task:
        task = await self.repository.get_by_id(task_id)
        if task is None:
            raise NotFoundError()
        return task

    async def assign(
        self, actor: Principal, task_id: UUID, assignee: UUID | None
    ) -> Task:
        task = await self.get(task_id)
        project = await ProjectService(self.session).get(
            actor, task.project_id, "task:manage", writable=True
        )
        await self.verify_assignee(project, assignee)
        task.assignee_id = assignee
        await record(self.session, actor.user_id, "task.assign", task.id)
        return task

    async def change_status(self, actor: Principal, task_id: UUID, status: str) -> Task:
        task = await self.get(task_id)
        # Lock project for all task mutations; re-read task to avoid stale assignment.
        project = await self.session.scalar(
            select(Project).where(Project.id == task.project_id).with_for_update()
        )
        if project is None or project.status != "active":
            raise BadRequestError("Project is not active.")
        team = await self.session.get(Team, project.team_id)
        if team is None or team.status != TeamStatus.ACTIVE:
            raise BadRequestError("Team is not active.")
        await self.session.refresh(task)
        if not actor.allows("task:manage", team_id=project.team_id):
            actor.require(
                "task:update", team_id=project.team_id, owner_id=task.assignee_id
            )
        if status == "done":
            blocked = await self.session.scalar(
                select(TaskDependency.id)
                .join(Task, Task.id == TaskDependency.depends_on_id)
                .where(TaskDependency.task_id == task.id, Task.status != "done")
                .limit(1)
            )
            if blocked is not None:
                raise BadRequestError("Complete dependencies first.")
        task.status = status
        await record(self.session, actor.user_id, "task.status", task.id)
        return task

    async def dependency(
        self, actor: Principal, task_id: UUID, depends_on_id: UUID
    ) -> TaskDependency:
        task = await self.get(task_id)
        await ProjectService(self.session).get(
            actor, task.project_id, "task:manage", writable=True
        )
        other = await self.get(depends_on_id)
        if other.project_id != task.project_id:
            raise BadRequestError("Dependencies must be within the same project.")
        rows = await self.session.execute(
            select(TaskDependency.task_id, TaskDependency.depends_on_id)
            .join(Task, Task.id == TaskDependency.task_id)
            .where(Task.project_id == task.project_id)
        )
        if creates_cycle([(row[0], row[1]) for row in rows], task_id, depends_on_id):
            raise BadRequestError("Task dependency would create a cycle.")
        dependency = TaskDependency(task_id=task_id, depends_on_id=depends_on_id)
        self.session.add(dependency)
        await self.session.flush()
        await record(self.session, actor.user_id, "task.dependency", dependency.id)
        return dependency
