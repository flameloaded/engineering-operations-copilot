from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, ForbiddenError, NotFoundError
from app.modules.audit.service import record
from app.modules.auth.service import AuthService, revoke_user_sessions
from app.modules.permissions.policy import Principal
from app.modules.roles.models import Role, UserRole
from app.modules.teams.enums import TeamStatus
from app.modules.teams.models import Team, TeamMembership
from app.modules.users.enums import UserStatus
from app.modules.users.models import User
from app.modules.users.repository import UserRepository
from app.modules.users.schemas import InvitationView, UserCreate, UserView
from app.modules.users.validators import normalize_email
from app.shared.constants import SYSTEM_ADMIN_ROLE


class UserService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repository = UserRepository(session)

    async def invite(self, actor: Principal, payload: UserCreate) -> InvitationView:
        actor.require("user:invite")
        team = await self.session.get(Team, payload.team_id)
        if team is None or team.status != TeamStatus.ACTIVE:
            raise BadRequestError("An active team is required.")
        user = await self.repository.create(
            User(
                email=normalize_email(payload.email),
                display_name=payload.display_name or None,
                status=UserStatus.PENDING,
                is_system_only=False,
            )
        )
        self.session.add(TeamMembership(user_id=user.id, team_id=team.id))
        token = await AuthService(self.session).issue_action(user, "invite")
        await record(self.session, actor.user_id, "user.invite", user.id)
        return InvitationView(
            user=UserView.model_validate(user), activation_token=token
        )

    async def manageable_user(self, actor: Principal, user_id: UUID) -> User:
        actor.require_admin()
        if actor.user_id == user_id:
            raise ForbiddenError(
                "Use the account recovery procedure for your own account."
            )
        user = await self.session.scalar(
            select(User).where(User.id == user_id).with_for_update()
        )
        if user is None:
            raise NotFoundError()
        protected = await self.session.scalar(
            select(UserRole.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(
                UserRole.user_id == user_id,
                Role.key == SYSTEM_ADMIN_ROLE,
                Role.is_system.is_(True),
            )
            .limit(1)
        )
        if protected is not None or user.is_system_only:
            raise ForbiddenError("Protected account must be managed out of band.")
        return user

    async def change_status(
        self, actor: Principal, user_id: UUID, status: UserStatus
    ) -> User:
        user = await self.manageable_user(actor, user_id)
        if status not in {
            UserStatus.SUSPENDED,
            UserStatus.DEACTIVATED,
            UserStatus.ACTIVE,
        } or (
            status == UserStatus.ACTIVE
            and (not user.password_hash or user.status != UserStatus.SUSPENDED)
        ):
            raise BadRequestError("Unsupported account transition.")
        if status == UserStatus.ACTIVE:
            from app.modules.permissions.service import principal_for

            if not (await principal_for(self.session, user)).memberships:
                raise BadRequestError("An active team membership is required.")
        user.status = status
        await revoke_user_sessions(self.session, user.id)
        await record(self.session, actor.user_id, "user.status", user.id)
        return user

    async def issue_recovery(
        self, actor: Principal, user_id: UUID, purpose: str
    ) -> str:
        user = await self.manageable_user(actor, user_id)
        if (purpose == "invite" and user.status != UserStatus.PENDING) or (
            purpose == "reset" and user.status != UserStatus.ACTIVE
        ):
            raise BadRequestError("Account state does not allow this action.")
        token = await AuthService(self.session).issue_action(user, purpose)
        await record(self.session, actor.user_id, "user.issue_" + purpose, user.id)
        return token
