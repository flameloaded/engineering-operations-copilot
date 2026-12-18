from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import UnauthorizedError
from app.db.session import get_database_session_factory
from app.db.unit_of_work import WorkSession
from app.modules.auth.models import AuthSession
from app.modules.auth.service import AuthService
from app.modules.auth.session_binding import SessionBoundPrincipal
from app.modules.permissions.policy import Principal
from app.modules.users.models import User

bearer = HTTPBearer(auto_error=False)


BearerCredentials = Annotated[
    HTTPAuthorizationCredentials | None,
    Depends(bearer),
]


@dataclass(frozen=True)
class Identity:
    user: User
    session: AuthSession
    principal: Principal


def _require_bearer_token(
    credentials: HTTPAuthorizationCredentials | None,
) -> str:
    """Validate and extract an access token."""

    if (
        credentials is None
        or credentials.scheme.lower() != "bearer"
        or not 32 <= len(credentials.credentials) <= 128
    ):
        raise UnauthorizedError()

    return credentials.credentials


async def _authenticate_identity(
    session: AsyncSession,
    token: str,
) -> Identity:
    """Authenticate an access token using the supplied session."""

    user, auth, principal = await AuthService(session).authenticate(
        token,
    )

    return Identity(
        user=user,
        session=auth,
        principal=principal,
    )


async def current_identity(
    session: WorkSession,
    credentials: BearerCredentials,
) -> Identity:
    """Provide the authenticated identity for regular API requests."""

    token = _require_bearer_token(credentials)

    return await _authenticate_identity(
        session=session,
        token=token,
    )


async def get_generation_principal(
    request: Request,
    credentials: BearerCredentials,
) -> SessionBoundPrincipal:
    """Authenticate and bind a request to its original access session."""

    token = _require_bearer_token(credentials)

    session_factory = get_database_session_factory(request)

    async with session_factory.begin() as session:
        identity = await _authenticate_identity(
            session=session,
            token=token,
        )

        principal = SessionBoundPrincipal.bind(
            identity.principal,
            auth_session_id=identity.session.id,
            access_digest=identity.session.access_digest,
        )

    return principal


CurrentIdentity = Annotated[
    Identity,
    Depends(current_identity, scope="function"),
]


GenerationPrincipal = Annotated[
    Principal,
    Depends(get_generation_principal),
]
