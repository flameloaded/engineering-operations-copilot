from uuid import UUID

from fastapi import APIRouter

from app.db.unit_of_work import WorkSession
from app.modules.auth.dependencies import CurrentIdentity
from app.modules.intelligence.service import IntelligenceService, ProjectSnapshot
from app.schemas.responses import SuccessResponse

router = APIRouter(tags=["Engineering intelligence"])


@router.get("/projects/{project_id}/snapshot")
async def snapshot(
    project_id: UUID, identity: CurrentIdentity, session: WorkSession
) -> SuccessResponse[ProjectSnapshot]:
    return SuccessResponse.create(
        await IntelligenceService(session).snapshot(identity.principal, project_id)
    )
