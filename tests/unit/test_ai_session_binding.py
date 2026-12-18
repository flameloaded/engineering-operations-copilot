import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import UnauthorizedError
from app.modules.auth import service as auth_service
from app.modules.auth.models import AuthSession
from app.modules.auth.security import digest_token
from app.modules.auth.service import AuthService
from app.modules.auth.session_binding import SessionBoundPrincipal
from app.modules.permissions.policy import Grant, Principal
from app.modules.users.enums import UserStatus
from app.modules.users.models import User


@pytest.fixture
def bound_session(monkeypatch):
    """Provide a controlled user and authenticated access session."""

    user_id = uuid4()

    team_id = uuid4()

    session_id = uuid4()

    timestamp = datetime.now(UTC)

    access_digest = digest_token(
        "original-test-access-token",
    )

    principal = Principal(
        user_id=user_id,
        memberships=frozenset(),
        grants=frozenset(),
    )

    actor = SessionBoundPrincipal.bind(
        principal,
        auth_session_id=session_id,
        access_digest=access_digest,
    )

    fresh_principal = Principal(
        user_id=user_id,
        memberships=frozenset({team_id}),
        grants=frozenset(
            {
                Grant("report:read:team", team_id),
                Grant("task:read:team", team_id),
            }
        ),
    )

    user = User(
        id=user_id,
        email="session-test@example.com",
        status=UserStatus.ACTIVE,
    )

    auth = AuthSession(
        id=session_id,
        user_id=user_id,
        access_digest=access_digest,
        refresh_digest=digest_token(
            "test-refresh-token",
        ),
        access_expires_at=timestamp + timedelta(minutes=15),
        expires_at=timestamp + timedelta(days=7),
        revoked_at=None,
    )

    session = MagicMock(spec=AsyncSession)

    session.scalar.side_effect = [
        user,
        auth,
    ]

    eligibility = AsyncMock(
        return_value=fresh_principal,
    )

    monkeypatch.setattr(
        auth_service,
        "eligible",
        eligibility,
    )

    monkeypatch.setattr(
        auth_service,
        "now",
        lambda: timestamp,
    )

    return SimpleNamespace(
        actor=actor,
        user=user,
        auth=auth,
        session=session,
        service=AuthService(session),
        timestamp=timestamp,
        fresh_principal=fresh_principal,
        eligibility=eligibility,
    )


def test_valid_bound_session(bound_session):
    """Refresh permissions without losing session identity."""

    result = asyncio.run(
        bound_session.service.revalidate_bound_principal(
            bound_session.actor,
        )
    )

    assert isinstance(
        result,
        SessionBoundPrincipal,
    )

    assert result.matches_session(
        bound_session.actor,
    )

    assert result.memberships == (bound_session.fresh_principal.memberships)

    assert result.grants == (bound_session.fresh_principal.grants)

    assert bound_session.actor.access_digest not in repr(result)

    assert bound_session.session.scalar.await_count == 2

    bound_session.eligibility.assert_awaited_once_with(
        bound_session.session,
        bound_session.user,
    )


@pytest.mark.parametrize(
    "condition",
    [
        "missing_user",
        "missing_session",
        "wrong_owner",
        "revoked",
        "access_expired",
        "session_expired",
        "rotated_access",
    ],
)
def test_invalid_bound_session(
    bound_session,
    condition,
):
    """Reject missing, expired, revoked or rotated access sessions."""

    user = bound_session.user

    auth = bound_session.auth

    if condition == "missing_user":
        user = None

    elif condition == "missing_session":
        auth = None

    elif condition == "wrong_owner":
        auth.user_id = uuid4()

    elif condition == "revoked":
        auth.revoked_at = bound_session.timestamp

    elif condition == "access_expired":
        auth.access_expires_at = bound_session.timestamp

    elif condition == "session_expired":
        auth.expires_at = bound_session.timestamp

    elif condition == "rotated_access":
        auth.access_digest = digest_token(
            "rotated-test-access-token",
        )

    bound_session.session.scalar.side_effect = [
        user,
        auth,
    ]

    with pytest.raises(UnauthorizedError):
        asyncio.run(
            bound_session.service.revalidate_bound_principal(
                bound_session.actor,
            )
        )

    bound_session.eligibility.assert_not_awaited()
