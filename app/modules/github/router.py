from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.db.unit_of_work import WorkSession
from app.modules.auth.dependencies import CurrentIdentity
from app.modules.github.models import GitHubItem
from app.modules.github.schemas import ItemView, RepositoryInput, RepositoryView
from app.modules.github.service import GitHubService
from app.schemas.responses import SuccessResponse
from app.shared.constants import PAGE_SIZE

router = APIRouter(prefix="/projects/{project_id}/github", tags=["GitHub"])


@router.post("/repository", status_code=201)
async def register(
    project_id: UUID,
    payload: RepositoryInput,
    identity: CurrentIdentity,
    session: WorkSession,
) -> SuccessResponse[RepositoryView]:
    return SuccessResponse.create(
        RepositoryView.model_validate(
            await GitHubService(session).register(
                identity.principal, project_id, payload
            )
        )
    )


@router.get("/repository")
async def repository(
    project_id: UUID, identity: CurrentIdentity, session: WorkSession
) -> SuccessResponse[RepositoryView]:
    return SuccessResponse.create(
        RepositoryView.model_validate(
            await GitHubService(session).get(identity.principal, project_id)
        )
    )


@router.post("/sync")
async def sync(
    project_id: UUID, identity: CurrentIdentity, session: WorkSession
) -> SuccessResponse[int]:
    return SuccessResponse.create(
        await GitHubService(session).sync(identity.principal, project_id)
    )


@router.get("/items")
async def items(
    project_id: UUID,
    identity: CurrentIdentity,
    session: WorkSession,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SuccessResponse[list[ItemView]]:
    repo = await GitHubService(session).get(identity.principal, project_id)
    rows = await session.scalars(
        select(GitHubItem)
        .where(GitHubItem.repository_id == repo.id)
        .order_by(GitHubItem.number, GitHubItem.kind)
        .offset(offset)
        .limit(PAGE_SIZE)
    )
    return SuccessResponse.create([ItemView.model_validate(row) for row in rows])
