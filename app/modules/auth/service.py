import asyncio
from datetime import timedelta
from hmac import compare_digest
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, ForbiddenError, UnauthorizedError
from app.modules.audit.service import record
from app.modules.auth.models import ActionToken, AuthSession
from app.modules.auth.schemas import TokenPair
from app.modules.auth.security import (
    digest_token,
    hash_password,
    new_token,
    now,
    verify_password,
)
from app.modules.auth.session_binding import SessionBoundPrincipal
from app.modules.permissions.policy import Principal
from app.modules.permissions.service import principal_for
from app.modules.users.enums import UserStatus
from app.modules.users.models import User
from app.modules.users.repository import UserRepository
from app.modules.users.validators import normalize_email
from app.shared.constants import (
    ACCESS_TOKEN_MINUTES,
    ACTION_TOKEN_MINUTES,
    SESSION_DAYS,
)

# Limit concurrent expensive password derivations in a single server process.
_password_slots = asyncio.Semaphore(2)


async def password_hash(password: str) -> str:
    async with _password_slots:
        return await asyncio.to_thread(hash_password, password)


async def check_password(password: str, stored: str | None) -> bool:
    async with _password_slots:
        return await asyncio.to_thread(verify_password, password, stored)


async def eligible(session: AsyncSession, user: User) -> Principal:
    if user.status != UserStatus.ACTIVE:
        raise UnauthorizedError("Invalid or expired credentials.")
    principal = await principal_for(session, user)
    if not user.is_system_only and not principal.memberships:
        raise UnauthorizedError("Invalid or expired credentials.")
    return principal


async def revoke_user_sessions(session: AsyncSession, user_id: UUID) -> None:
    await session.execute(
        update(AuthSession)
        .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=now())
    )


class AuthService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def login(self, email: str, password: str) -> TokenPair:
        try:
            user = await UserRepository(self.session).get_by_email(
                normalize_email(email)
            )
        except BadRequestError:
            user = None
        valid = await check_password(password, user.password_hash if user else None)
        if user is None or not valid:
            raise UnauthorizedError("Invalid or expired credentials.")
        # Serialize issuance with account/password changes, and recheck the verified hash.
        old_hash = user.password_hash
        locked = await self.session.scalar(
            select(User)
            .where(User.id == user.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if locked is None or locked.password_hash != old_hash:
            raise UnauthorizedError("Invalid or expired credentials.")
        await eligible(self.session, locked)
        access, refresh = new_token(), new_token()
        issued = now()
        self.session.add(
            AuthSession(
                user_id=locked.id,
                access_digest=digest_token(access),
                refresh_digest=digest_token(refresh),
                access_expires_at=issued + timedelta(minutes=ACCESS_TOKEN_MINUTES),
                expires_at=issued + timedelta(days=SESSION_DAYS),
            )
        )
        await record(self.session, locked.id, "auth.login")
        return TokenPair(
            access_token=access,
            refresh_token=refresh,
            expires_in=ACCESS_TOKEN_MINUTES * 60,
        )

    async def authenticate(self, token: str) -> tuple[User, AuthSession, Principal]:
        auth = await self.session.scalar(
            select(AuthSession).where(AuthSession.access_digest == digest_token(token))
        )
        if (
            auth is None
            or auth.revoked_at is not None
            or min(auth.access_expires_at, auth.expires_at) <= now()
        ):
            raise UnauthorizedError("Invalid or expired credentials.")
        user = await self.session.get(User, auth.user_id)
        if user is None:
            raise UnauthorizedError()
        return user, auth, await eligible(self.session, user)

    async def revalidate_bound_principal(
        self,
        actor: SessionBoundPrincipal,
    ) -> SessionBoundPrincipal:
        """Revalidate the original access session and current permissions."""

        # Lock the user first, matching the existing
        # authentication lock order.
        user = await self.session.scalar(
            select(User)
            .where(
                User.id == actor.user_id,
            )
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )

        if user is None:
            raise UnauthorizedError(
                "Invalid or expired credentials.",
            )

        # Verify and lock the original authentication session.
        auth = await self.session.scalar(
            select(AuthSession)
            .where(
                AuthSession.id == actor.auth_session_id,
                AuthSession.user_id == actor.user_id,
            )
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )

        if (
            auth is None
            or auth.user_id != actor.user_id
            or auth.revoked_at is not None
            or min(
                auth.access_expires_at,
                auth.expires_at,
            )
            <= now()
            or not compare_digest(
                auth.access_digest,
                actor.access_digest,
            )
        ):
            raise UnauthorizedError(
                "Invalid or expired credentials.",
            )

        # Reload current user eligibility and permissions.
        principal = await eligible(
            self.session,
            user,
        )

        return SessionBoundPrincipal.bind(
            principal,
            auth_session_id=actor.auth_session_id,
            access_digest=actor.access_digest,
        )

    async def refresh(self, token: str) -> TokenPair:
        # Lock user before session, matching account-change lock order.
        digest = digest_token(token)
        candidate = await self.session.scalar(
            select(AuthSession).where(AuthSession.refresh_digest == digest)
        )
        if candidate is None:
            raise UnauthorizedError("Invalid or expired credentials.")
        user = await self.session.scalar(
            select(User)
            .where(User.id == candidate.user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        auth = await self.session.scalar(
            select(AuthSession)
            .where(AuthSession.id == candidate.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if (
            user is None
            or auth is None
            or auth.refresh_digest != digest
            or auth.revoked_at is not None
            or auth.expires_at <= now()
        ):
            raise UnauthorizedError("Invalid or expired credentials.")
        await eligible(self.session, user)
        access, refresh = new_token(), new_token()
        auth.access_digest = digest_token(access)
        auth.refresh_digest = digest_token(refresh)
        auth.access_expires_at = min(
            now() + timedelta(minutes=ACCESS_TOKEN_MINUTES), auth.expires_at
        )
        await record(self.session, user.id, "auth.refresh", auth.id)
        return TokenPair(
            access_token=access,
            refresh_token=refresh,
            expires_in=max(0, int((auth.access_expires_at - now()).total_seconds())),
        )

    async def issue_action(self, user: User, purpose: str) -> str:
        if purpose not in {"invite", "reset"}:
            raise BadRequestError()
        await self.session.execute(
            update(ActionToken)
            .where(ActionToken.user_id == user.id, ActionToken.used_at.is_(None))
            .values(used_at=now())
        )
        token = new_token()
        self.session.add(
            ActionToken(
                user_id=user.id,
                purpose=purpose,
                digest=digest_token(token),
                expires_at=now() + timedelta(minutes=ACTION_TOKEN_MINUTES),
            )
        )
        return token

    async def redeem(self, token: str, password: str, purpose: str) -> None:
        digest = digest_token(token)
        candidate = await self.session.scalar(
            select(ActionToken).where(ActionToken.digest == digest)
        )
        if candidate is None:
            raise UnauthorizedError("Invalid or expired activation/reset token.")
        user = await self.session.scalar(
            select(User)
            .where(User.id == candidate.user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        action = await self.session.scalar(
            select(ActionToken)
            .where(ActionToken.id == candidate.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if (
            user is None
            or action is None
            or action.purpose != purpose
            or action.used_at is not None
            or action.expires_at <= now()
        ):
            raise UnauthorizedError("Invalid or expired activation/reset token.")
        if (purpose == "invite" and user.status != UserStatus.PENDING) or (
            purpose == "reset" and user.status != UserStatus.ACTIVE
        ):
            raise ForbiddenError()
        principal = await principal_for(self.session, user)
        if not user.is_system_only and not principal.memberships:
            raise ForbiddenError("An active engineering team membership is required.")
        user.password_hash = await password_hash(password)
        user.status = UserStatus.ACTIVE
        action.used_at = now()
        await revoke_user_sessions(self.session, user.id)
        await record(self.session, user.id, "auth." + purpose, user.id)

    async def logout(self, auth: AuthSession) -> None:
        auth.revoked_at = now()
        await record(self.session, auth.user_id, "auth.logout", auth.id)
