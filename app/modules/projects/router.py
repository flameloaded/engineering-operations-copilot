from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.db.unit_of_work import WorkSession
from app.modules.audit.service import record
from app.modules.auth.dependencies import CurrentIdentity
from app.modules.projects.models import Sprint
from app.modules.projects.schemas import (
    ProjectCreate,
    ProjectStatusInput,
    ProjectView,
    SprintCreate,
    SprintView,
)
from app.modules.projects.service import ProjectService
from app.schemas.responses import SuccessResponse
from app.shared.constants import PAGE_SIZE

router = APIRouter(prefix="/projects", tags=["Projects and sprints"])


@router.get("")
async def projects(
    identity: CurrentIdentity,
    session: WorkSession,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SuccessResponse[list[ProjectView]]:
    rows = await ProjectService(session).list(identity.principal, offset, PAGE_SIZE)
    return SuccessResponse.create([ProjectView.model_validate(row) for row in rows])


@router.post("", status_code=201)
async def create(
    payload: ProjectCreate, identity: CurrentIdentity, session: WorkSession
) -> SuccessResponse[ProjectView]:
    return SuccessResponse.create(
        ProjectView.model_validate(
            await ProjectService(session).create(identity.principal, payload)
        )
    )


@router.get("/{project_id}")
async def project(
    project_id: UUID, identity: CurrentIdentity, session: WorkSession
) -> SuccessResponse[ProjectView]:
    return SuccessResponse.create(
        ProjectView.model_validate(
            await ProjectService(session).get(identity.principal, project_id)
        )
    )


@router.patch("/{project_id}/status")
async def status(
    project_id: UUID,
    payload: ProjectStatusInput,
    identity: CurrentIdentity,
    session: WorkSession,
) -> SuccessResponse[ProjectView]:
    project = await ProjectService(session).get(
        identity.principal, project_id, "project:manage", lock=True
    )
    project.status = payload.status
    await record(session, identity.user.id, "project.status", project.id)
    return SuccessResponse.create(ProjectView.model_validate(project))


@router.get("/{project_id}/sprints")
async def sprints(
    project_id: UUID,
    identity: CurrentIdentity,
    session: WorkSession,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SuccessResponse[list[SprintView]]:
    await ProjectService(session).get(identity.principal, project_id)
    rows = await session.scalars(
        select(Sprint)
        .where(Sprint.project_id == project_id)
        .order_by(Sprint.starts_on, Sprint.id)
        .offset(offset)
        .limit(PAGE_SIZE)
    )
    return SuccessResponse.create([SprintView.model_validate(row) for row in rows])


@router.post("/{project_id}/sprints", status_code=201)
async def sprint(
    project_id: UUID,
    payload: SprintCreate,
    identity: CurrentIdentity,
    session: WorkSession,
) -> SuccessResponse[SprintView]:
    return SuccessResponse.create(
        SprintView.model_validate(
            await ProjectService(session).create_sprint(
                identity.principal, project_id, payload
            )
        )
    )
