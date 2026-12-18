from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response

from app.db.unit_of_work import WorkSession
from app.modules.auth.dependencies import CurrentIdentity
from app.modules.users.repository import UserRepository
from app.modules.users.schemas import (
    InvitationView,
    UserCreate,
    UserStatusInput,
    UserView,
)
from app.modules.users.service import UserService
from app.schemas.responses import SuccessResponse
from app.shared.constants import (
    HTTP_CACHE_CONTROL_HEADER,
    HTTP_CACHE_CONTROL_NO_STORE,
    PAGE_SIZE,
)

router = APIRouter(prefix="/users", tags=["Users"])


@router.get("")
async def list_users(
    identity: CurrentIdentity,
    session: WorkSession,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=PAGE_SIZE)] = PAGE_SIZE,
) -> SuccessResponse[list[UserView]]:
    identity.principal.require("user:read")
    users = await UserRepository(session).list_all(offset=offset, limit=limit)
    return SuccessResponse.create([UserView.model_validate(user) for user in users])


@router.post("", status_code=201)
async def invite(
    payload: UserCreate,
    identity: CurrentIdentity,
    session: WorkSession,
    response: Response,
) -> SuccessResponse[InvitationView]:
    response.headers[HTTP_CACHE_CONTROL_HEADER] = HTTP_CACHE_CONTROL_NO_STORE
    return SuccessResponse.create(
        await UserService(session).invite(identity.principal, payload)
    )


@router.patch("/{user_id}/status")
async def status(
    user_id: UUID,
    payload: UserStatusInput,
    identity: CurrentIdentity,
    session: WorkSession,
) -> SuccessResponse[UserView]:
    user = await UserService(session).change_status(
        identity.principal, user_id, payload.status
    )
    return SuccessResponse.create(UserView.model_validate(user))


@router.post("/{user_id}/reinvite")
async def reinvite(
    user_id: UUID, identity: CurrentIdentity, session: WorkSession, response: Response
) -> SuccessResponse[str]:
    response.headers[HTTP_CACHE_CONTROL_HEADER] = HTTP_CACHE_CONTROL_NO_STORE
    return SuccessResponse.create(
        await UserService(session).issue_recovery(identity.principal, user_id, "invite")
    )


@router.post("/{user_id}/password-reset")
async def password_reset(
    user_id: UUID, identity: CurrentIdentity, session: WorkSession, response: Response
) -> SuccessResponse[str]:
    response.headers[HTTP_CACHE_CONTROL_HEADER] = HTTP_CACHE_CONTROL_NO_STORE
    return SuccessResponse.create(
        await UserService(session).issue_recovery(identity.principal, user_id, "reset")
    )
