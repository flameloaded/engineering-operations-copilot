from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, ForbiddenError, NotFoundError
from app.modules.audit.service import record
from app.modules.permissions.models import Permission
from app.modules.permissions.policy import PERMISSION_CODES, Principal
from app.modules.roles.enums import RoleAssignmentScope
from app.modules.roles.models import Role, RolePermission, UserRole
from app.modules.roles.repository import RoleRepository
from app.modules.roles.schemas import AssignmentInput, RoleCreate
from app.modules.teams.enums import TeamMembershipStatus, TeamStatus
from app.modules.teams.models import Team, TeamMembership
from app.modules.users.models import User
from app.shared.constants import SYSTEM_ADMIN_ROLE


class RoleService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repository = RoleRepository(session)

    async def create(self, actor: Principal, payload: RoleCreate) -> Role:
        actor.require_admin()
        if payload.key == SYSTEM_ADMIN_ROLE:
            raise ForbiddenError()
        role = await self.repository.create(
            Role(**payload.model_dump(), is_system=False)
        )
        await record(self.session, actor.user_id, "role.create", role.id)
        return role

    async def editable_role(self, role_id: UUID) -> Role:
        role = await self.session.scalar(
            select(Role).where(Role.id == role_id).with_for_update()
        )
        if role is None:
            raise NotFoundError()
        if role.is_system:
            raise ForbiddenError("System roles cannot be edited through the API.")
        return role

    async def set_permissions(
        self, actor: Principal, role_id: UUID, codes: set[str]
    ) -> list[str]:
        actor.require_admin()
        role = await self.editable_role(role_id)
        if not codes <= PERMISSION_CODES or (
            role.assignment_scope == RoleAssignmentScope.TEAM
            and any(code.endswith(":global") for code in codes)
        ):
            raise BadRequestError("Invalid permission for the role scope.")
        permissions = list(
            (
                await self.session.scalars(
                    select(Permission).where(Permission.code.in_(codes))
                )
            ).all()
        )
        if {permission.code for permission in permissions} != codes:
            raise BadRequestError("Permission catalogue is not seeded.")
        await self.session.execute(
            delete(RolePermission).where(RolePermission.role_id == role_id)
        )
        self.session.add_all(
            [RolePermission(role_id=role_id, permission_id=p.id) for p in permissions]
        )
        await record(self.session, actor.user_id, "role.permissions", role_id)
        return sorted(codes)

    async def assign(
        self, actor: Principal, user_id: UUID, payload: AssignmentInput
    ) -> UserRole:
        actor.require_admin()
        user = await self.session.scalar(
            select(User).where(User.id == user_id).with_for_update()
        )
        role = await self.editable_role(payload.role_id)
        if user is None:
            raise NotFoundError()
        if (role.assignment_scope == RoleAssignmentScope.TEAM) != (
            payload.team_id is not None
        ):
            raise BadRequestError("Role and assignment context do not match.")
        if payload.team_id is not None:
            membership = await self.session.scalar(
                select(TeamMembership)
                .join(Team, Team.id == TeamMembership.team_id)
                .where(
                    TeamMembership.user_id == user_id,
                    TeamMembership.team_id == payload.team_id,
                    TeamMembership.status == TeamMembershipStatus.ACTIVE,
                    Team.status == TeamStatus.ACTIVE,
                )
            )
            if membership is None:
                raise BadRequestError("An active membership is required.")
        assignment = UserRole(
            user_id=user_id,
            role_id=role.id,
            team_id=payload.team_id,
            assignment_scope=role.assignment_scope,
        )
        self.session.add(assignment)
        await self.session.flush()
        await record(self.session, actor.user_id, "role.assign", assignment.id)
        return assignment

    async def revoke(
        self, actor: Principal, user_id: UUID, assignment_id: UUID
    ) -> None:
        actor.require_admin()
        assignment = await self.session.scalar(
            select(UserRole)
            .where(UserRole.id == assignment_id, UserRole.user_id == user_id)
            .with_for_update()
        )
        if assignment is None:
            raise NotFoundError()
        await self.editable_role(assignment.role_id)
        await self.session.delete(assignment)
        await record(self.session, actor.user_id, "role.revoke", assignment_id)
