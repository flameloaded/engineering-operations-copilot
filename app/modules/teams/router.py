from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.db.unit_of_work import WorkSession
from app.modules.auth.dependencies import CurrentIdentity
from app.modules.teams.models import TeamMembership
from app.modules.teams.schemas import (
    MembershipInput,
    MembershipView,
    TeamCreate,
    TeamView,
)
from app.modules.teams.service import TeamService
from app.schemas.responses import SuccessResponse
from app.shared.constants import PAGE_SIZE

router = APIRouter(prefix="/teams", tags=["Teams"])


@router.get("")
async def list_teams(
    identity: CurrentIdentity,
    session: WorkSession,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=PAGE_SIZE)] = PAGE_SIZE,
) -> SuccessResponse[list[TeamView]]:
    teams = await TeamService(session).list(identity.principal, offset, limit)
    return SuccessResponse.create([TeamView.model_validate(team) for team in teams])


@router.post("", status_code=201)
async def create(
    payload: TeamCreate, identity: CurrentIdentity, session: WorkSession
) -> SuccessResponse[TeamView]:
    return SuccessResponse.create(
        TeamView.model_validate(
            await TeamService(session).create(identity.principal, payload)
        )
    )


@router.put("/{team_id}/members")
async def membership(
    team_id: UUID,
    payload: MembershipInput,
    identity: CurrentIdentity,
    session: WorkSession,
) -> SuccessResponse[MembershipView]:
    return SuccessResponse.create(
        MembershipView.model_validate(
            await TeamService(session).set_membership(
                identity.principal, team_id, payload
            )
        )
    )


@router.get("/{team_id}/members")
async def members(
    team_id: UUID,
    identity: CurrentIdentity,
    session: WorkSession,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SuccessResponse[list[MembershipView]]:
    identity.principal.require("team:read", team_id=team_id)
    rows = await session.scalars(
        select(TeamMembership)
        .where(TeamMembership.team_id == team_id)
        .order_by(TeamMembership.id)
        .offset(offset)
        .limit(PAGE_SIZE)
    )
    return SuccessResponse.create([MembershipView.model_validate(row) for row in rows])
