from fastapi import APIRouter

from app.modules.auth.dependencies import CurrentIdentity
from app.modules.permissions.policy import PERMISSION_CODES
from app.schemas.responses import SuccessResponse

router = APIRouter(prefix="/permissions", tags=["Permissions"])


@router.get("")
async def permissions(identity: CurrentIdentity) -> SuccessResponse[list[str]]:
    identity.principal.require("role:read")
    return SuccessResponse.create(sorted(PERMISSION_CODES))
