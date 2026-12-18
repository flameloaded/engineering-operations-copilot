from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.db.unit_of_work import WorkSession
from app.modules.auth.dependencies import CurrentIdentity
from app.modules.projects.service import ProjectService
from app.modules.tasks.models import Task, TaskDependency
from app.modules.tasks.schemas import (
    DependencyInput,
    DependencyView,
    TaskAssign,
    TaskCreate,
    TaskStatusInput,
    TaskView,
)
from app.modules.tasks.service import TaskService
from app.schemas.responses import SuccessResponse
from app.shared.constants import PAGE_SIZE

router = APIRouter(tags=["Tasks"])


@router.get("/projects/{project_id}/tasks")
async def tasks(
    project_id: UUID,
    identity: CurrentIdentity,
    session: WorkSession,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SuccessResponse[list[TaskView]]:
    await ProjectService(session).get(identity.principal, project_id, "task:read")
    rows = await session.scalars(
        select(Task)
        .where(Task.project_id == project_id)
        .order_by(Task.id)
        .offset(offset)
        .limit(PAGE_SIZE)
    )
    return SuccessResponse.create([TaskView.model_validate(row) for row in rows])


@router.post("/projects/{project_id}/tasks", status_code=201)
async def create(
    project_id: UUID,
    payload: TaskCreate,
    identity: CurrentIdentity,
    session: WorkSession,
) -> SuccessResponse[TaskView]:
    return SuccessResponse.create(
        TaskView.model_validate(
            await TaskService(session).create(identity.principal, project_id, payload)
        )
    )


@router.patch("/tasks/{task_id}/status")
async def status(
    task_id: UUID,
    payload: TaskStatusInput,
    identity: CurrentIdentity,
    session: WorkSession,
) -> SuccessResponse[TaskView]:
    return SuccessResponse.create(
        TaskView.model_validate(
            await TaskService(session).change_status(
                identity.principal, task_id, payload.status
            )
        )
    )


@router.patch("/tasks/{task_id}/assignee")
async def assign(
    task_id: UUID, payload: TaskAssign, identity: CurrentIdentity, session: WorkSession
) -> SuccessResponse[TaskView]:
    return SuccessResponse.create(
        TaskView.model_validate(
            await TaskService(session).assign(
                identity.principal, task_id, payload.assignee_id
            )
        )
    )


@router.post("/tasks/{task_id}/dependencies", status_code=201)
async def dependency(
    task_id: UUID,
    payload: DependencyInput,
    identity: CurrentIdentity,
    session: WorkSession,
) -> SuccessResponse[DependencyView]:
    return SuccessResponse.create(
        DependencyView.model_validate(
            await TaskService(session).dependency(
                identity.principal, task_id, payload.depends_on_id
            )
        )
    )


@router.get("/tasks/{task_id}/dependencies")
async def dependencies(
    task_id: UUID,
    identity: CurrentIdentity,
    session: WorkSession,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SuccessResponse[list[DependencyView]]:
    task = await TaskService(session).get(task_id)
    await ProjectService(session).get(identity.principal, task.project_id, "task:read")
    rows = await session.scalars(
        select(TaskDependency)
        .where(TaskDependency.task_id == task_id)
        .order_by(TaskDependency.id)
        .offset(offset)
        .limit(PAGE_SIZE)
    )
    return SuccessResponse.create([DependencyView.model_validate(row) for row in rows])
