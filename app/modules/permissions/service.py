from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.permissions.models import Permission
from app.modules.permissions.policy import PERMISSION_CODES, Grant, Principal
from app.modules.roles.enums import RoleAssignmentScope
from app.modules.roles.models import Role, RolePermission, UserRole
from app.modules.teams.enums import TeamMembershipStatus, TeamStatus
from app.modules.teams.models import Team, TeamMembership
from app.modules.users.models import User
from app.shared.constants import SYSTEM_ADMIN_ROLE


async def principal_for(session: AsyncSession, user: User) -> Principal:
    memberships = frozenset(
        (
            await session.scalars(
                select(TeamMembership.team_id)
                .join(Team, Team.id == TeamMembership.team_id)
                .where(
                    TeamMembership.user_id == user.id,
                    TeamMembership.status == TeamMembershipStatus.ACTIVE,
                    Team.status == TeamStatus.ACTIVE,
                )
            )
        ).all()
    )
    rows = await session.execute(
        select(UserRole, Role, Permission.code)
        .join(Role, Role.id == UserRole.role_id)
        .join(RolePermission, RolePermission.role_id == Role.id)
        .join(Permission, Permission.id == RolePermission.permission_id)
        .where(UserRole.user_id == user.id)
    )
    grants: set[Grant] = set()
    admin = False
    for assignment, role, code in rows:
        if (
            code not in PERMISSION_CODES
            or assignment.assignment_scope != role.assignment_scope
        ):
            continue
        if assignment.assignment_scope == RoleAssignmentScope.TEAM:
            if assignment.team_id not in memberships or code.endswith(":global"):
                continue
        elif assignment.team_id is not None:
            continue
        grants.add(Grant(code, assignment.team_id))
        if (
            role.is_system
            and role.key == SYSTEM_ADMIN_ROLE
            and assignment.team_id is None
        ):
            admin = True
    return Principal(user.id, memberships, frozenset(grants), admin)
