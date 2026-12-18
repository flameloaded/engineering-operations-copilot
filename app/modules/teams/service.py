from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, NotFoundError
from app.modules.audit.service import record
from app.modules.permissions.policy import Principal
from app.modules.teams.enums import TeamMembershipStatus, TeamStatus
from app.modules.teams.models import Team, TeamMembership
from app.modules.teams.repository import TeamRepository
from app.modules.teams.schemas import MembershipInput, TeamCreate
from app.modules.users.models import User


class TeamService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repository = TeamRepository(session)

    async def list(self, actor: Principal, offset: int, limit: int) -> list[Team]:
        query = select(Team)
        if not actor.allows("team:read"):
            permitted = [
                team
                for team in actor.memberships
                if actor.allows("team:read", team_id=team)
            ]
            query = query.where(Team.id.in_(permitted))
        return list(
            (
                await self.session.scalars(
                    query.order_by(Team.id).offset(offset).limit(limit)
                )
            ).all()
        )

    async def create(self, actor: Principal, payload: TeamCreate) -> Team:
        actor.require("team:manage")
        team = await self.repository.create(Team(**payload.model_dump()))
        await record(self.session, actor.user_id, "team.create", team.id)
        return team

    async def set_membership(
        self, actor: Principal, team_id: UUID, payload: MembershipInput
    ) -> TeamMembership:
        # Membership administration is global in this MVP to prevent delegation escalation.
        actor.require_admin()
        user = await self.session.scalar(
            select(User).where(User.id == payload.user_id).with_for_update()
        )
        team = await self.session.get(Team, team_id)
        if user is None or team is None:
            raise NotFoundError()
        if team.status != TeamStatus.ACTIVE or (
            payload.is_lead and payload.status != TeamMembershipStatus.ACTIVE
        ):
            raise BadRequestError("Invalid membership state.")
        membership = await self.session.scalar(
            select(TeamMembership)
            .where(TeamMembership.team_id == team_id, TeamMembership.user_id == user.id)
            .with_for_update()
        )
        if membership is None:
            membership = TeamMembership(
                team_id=team_id,
                user_id=user.id,
                status=payload.status,
                is_lead=payload.is_lead,
            )
            self.session.add(membership)
        else:
            membership.status = payload.status
            membership.is_lead = payload.is_lead
        if payload.status == TeamMembershipStatus.INACTIVE:
            # Remove scoped assignments, so rejoining does not silently restore privileges.
            from sqlalchemy import delete

            from app.modules.roles.models import UserRole

            await self.session.execute(
                delete(UserRole).where(
                    UserRole.team_id == team_id, UserRole.user_id == user.id
                )
            )
        await self.session.flush()
        await record(self.session, actor.user_id, "team.membership", membership.id)
        return membership
