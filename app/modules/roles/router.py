from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.db.unit_of_work import WorkSession
from app.modules.auth.dependencies import CurrentIdentity
from app.modules.permissions.models import Permission
from app.modules.roles.models import RolePermission, UserRole
from app.modules.roles.repository import RoleRepository
from app.modules.roles.schemas import (
    AssignmentInput,
    AssignmentView,
    PermissionSet,
    RoleCreate,
    RoleView,
)
from app.modules.roles.service import RoleService
from app.schemas.responses import SuccessResponse
from app.shared.constants import PAGE_SIZE

router = APIRouter(tags=["Roles"])


@router.get("/roles")
async def roles(
    identity: CurrentIdentity,
    session: WorkSession,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SuccessResponse[list[RoleView]]:
    identity.principal.require("role:read")
    return SuccessResponse.create(
        [
            RoleView.model_validate(role)
            for role in await RoleRepository(session).list_all(offset=offset)
        ]
    )


@router.post("/roles", status_code=201)
async def create(
    payload: RoleCreate, identity: CurrentIdentity, session: WorkSession
) -> SuccessResponse[RoleView]:
    return SuccessResponse.create(
        RoleView.model_validate(
            await RoleService(session).create(identity.principal, payload)
        )
    )


@router.put("/roles/{role_id}/permissions")
async def set_permissions(
    role_id: UUID,
    payload: PermissionSet,
    identity: CurrentIdentity,
    session: WorkSession,
) -> SuccessResponse[list[str]]:
    return SuccessResponse.create(
        await RoleService(session).set_permissions(
            identity.principal, role_id, payload.codes
        )
    )


@router.get("/roles/{role_id}/permissions")
async def role_permissions(
    role_id: UUID, identity: CurrentIdentity, session: WorkSession
) -> SuccessResponse[list[str]]:
    identity.principal.require("role:read")
    rows = await session.scalars(
        select(Permission.code)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .where(RolePermission.role_id == role_id)
        .order_by(Permission.code)
    )
    return SuccessResponse.create(list(rows.all()))


@router.post("/users/{user_id}/roles", status_code=201)
async def assign(
    user_id: UUID,
    payload: AssignmentInput,
    identity: CurrentIdentity,
    session: WorkSession,
) -> SuccessResponse[AssignmentView]:
    return SuccessResponse.create(
        AssignmentView.model_validate(
            await RoleService(session).assign(identity.principal, user_id, payload)
        )
    )


@router.get("/users/{user_id}/roles")
async def assignments(
    user_id: UUID,
    identity: CurrentIdentity,
    session: WorkSession,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SuccessResponse[list[AssignmentView]]:
    identity.principal.require("role:read")
    rows = await session.scalars(
        select(UserRole)
        .where(UserRole.user_id == user_id)
        .order_by(UserRole.id)
        .offset(offset)
        .limit(PAGE_SIZE)
    )
    return SuccessResponse.create([AssignmentView.model_validate(row) for row in rows])


@router.delete("/users/{user_id}/roles/{assignment_id}")
async def revoke(
    user_id: UUID, assignment_id: UUID, identity: CurrentIdentity, session: WorkSession
) -> SuccessResponse[str]:
    await RoleService(session).revoke(identity.principal, user_id, assignment_id)
    return SuccessResponse.create("Role revoked")
