from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from app.db.unit_of_work import WorkSession
from app.modules.audit.models import AuditLog
from app.modules.auth.dependencies import CurrentIdentity
from app.schemas.responses import SuccessResponse
from app.shared.constants import PAGE_SIZE

router = APIRouter(prefix="/audit", tags=["Audit"])


class AuditView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    actor_id: UUID | None
    resource_id: UUID | None
    action: str
    created_at: datetime


@router.get("")
async def audit(
    identity: CurrentIdentity,
    session: WorkSession,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SuccessResponse[list[AuditView]]:
    identity.principal.require("audit:read")
    rows = await session.scalars(
        select(AuditLog)
        .order_by(AuditLog.created_at.desc(), AuditLog.id)
        .offset(offset)
        .limit(PAGE_SIZE)
    )
    return SuccessResponse.create([AuditView.model_validate(row) for row in rows])
