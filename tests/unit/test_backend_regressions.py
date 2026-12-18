"""Regression tests for backend security boundaries; no external services."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock
from urllib.error import URLError
from uuid import uuid4

import pytest
from fastapi import Request
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    AppError,
    BadRequestError,
    ConflictError,
    ForbiddenError,
    ServiceUnavailableError,
    UnauthorizedError,
)
from app.db.unit_of_work import unit_of_work
from app.modules.auth import rate_limit
from app.modules.auth import service as auth_module
from app.modules.auth.dependencies import current_identity
from app.modules.auth.models import ActionToken, AuthSession
from app.modules.auth.repository import AuthSessionRepository
from app.modules.auth.security import digest_token, hash_password, verify_password
from app.modules.auth.service import AuthService, eligible
from app.modules.github import client as github_client
from app.modules.permissions.models import Permission
from app.modules.permissions.policy import Grant, Principal
from app.modules.permissions.repository import PermissionRepository
from app.modules.permissions.service import principal_for
from app.modules.roles.enums import RoleAssignmentScope
from app.modules.roles.models import Role, UserRole
from app.modules.roles.repository import RoleRepository
from app.modules.teams.models import Team
from app.modules.teams.repository import TeamRepository
from app.modules.users.enums import UserStatus
from app.modules.users.models import User
from app.modules.users.repository import UserRepository
from app.shared.constants import PASSWORD_MAX_LENGTH, TITLE_MAX_LENGTH


@pytest.fixture
def session():
    return MagicMock(spec=AsyncSession)


@pytest.mark.parametrize(
    ("repository_cls", "method", "model", "column"),
    [
        (AuthSessionRepository, "get_by_access_digest", AuthSession, "access_digest"),
        (AuthSessionRepository, "get_by_refresh_digest", AuthSession, "refresh_digest"),
        (PermissionRepository, "get_by_code", Permission, "code"),
        (RoleRepository, "get_by_key", Role, "key"),
        (TeamRepository, "get_by_slug", Team, "slug"),
        (UserRepository, "get_by_email", User, "email"),
    ],
)
@pytest.mark.parametrize("found", [True, False])
def test_repository_lookup(session, repository_cls, method, model, column, found):
    value = "lookup-value"
    expected = model(**{column: value}) if found else None
    result = MagicMock()
    result.one_or_none.return_value = expected
    session.scalars.return_value = result
    repository = repository_cls(session)
    assert asyncio.run(getattr(repository, method)(value)) is expected
    query = session.scalars.call_args.args[0].compile(dialect=postgresql.dialect())
    assert f"WHERE {model.__tablename__}.{column} =" in str(query)
    assert value in query.params.values()
    session.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "bad", [None, "invalid", "wrong$v1$" + "00" * 16 + "$" + "00" * 32]
)
def test_malformed_password_hash(bad):
    assert not verify_password("not-the-password", bad)


def test_password_length_limits():
    with pytest.raises(BadRequestError):
        hash_password("short")
    assert not verify_password("x" * (PASSWORD_MAX_LENGTH + 1), None)


@pytest.fixture
def request_for():
    def make(host="127.0.0.1"):
        return Request({"type": "http", "client": (host, 1234) if host else None})

    return make


def test_rate_limit_and_expiry(monkeypatch, request_for):
    monkeypatch.setattr(rate_limit, "_attempts", rate_limit.OrderedDict())
    monkeypatch.setattr(rate_limit, "monotonic", lambda: 100.0)
    for _ in range(8):
        rate_limit.allow_attempt(request_for())
    with pytest.raises(AppError) as exc:
        rate_limit.allow_attempt(request_for())
    assert exc.value.status_code == 429
    rate_limit.allow_attempt(request_for("127.0.0.2"))
    monkeypatch.setattr(rate_limit, "monotonic", lambda: 160.0)
    rate_limit.allow_attempt(request_for())
    assert list(rate_limit._attempts["127.0.0.1"]) == [160.0]


def test_rate_limit_unknown_client_and_bound(monkeypatch, request_for):
    monkeypatch.setattr(rate_limit, "_attempts", rate_limit.OrderedDict())
    monkeypatch.setattr(rate_limit, "monotonic", lambda: 1.0)
    rate_limit.allow_attempt(request_for(None))
    for index in range(4096):
        rate_limit.allow_attempt(request_for(f"client-{index}"))
    assert len(rate_limit._attempts) == 4096
    assert "unknown" not in rate_limit._attempts


@pytest.mark.parametrize(
    "credentials",
    [
        None,
        HTTPAuthorizationCredentials(scheme="Basic", credentials="a" * 40),
        HTTPAuthorizationCredentials(scheme="Bearer", credentials="short"),
    ],
)
def test_reject_invalid_auth_header(session, credentials):
    with pytest.raises(UnauthorizedError):
        asyncio.run(current_identity(session, credentials))
    session.scalar.assert_not_awaited()


@pytest.mark.parametrize(
    "state", ["missing", "expired", "revoked", "session_expired", "user_missing"]
)
def test_reject_invalid_access_session(session, state):
    now = datetime.now(UTC)
    auth = AuthSession(
        user_id=uuid4(),
        access_expires_at=now + timedelta(minutes=5),
        expires_at=now + timedelta(days=1),
    )
    if state == "expired":
        auth.access_expires_at = now - timedelta(seconds=1)
    elif state == "revoked":
        auth.revoked_at = now
    elif state == "session_expired":
        auth.expires_at = now - timedelta(seconds=1)
    session.scalar.return_value = None if state == "missing" else auth
    session.get.return_value = None
    with pytest.raises(UnauthorizedError):
        asyncio.run(AuthService(session).authenticate("test-token"))
    if state != "user_missing":
        session.get.assert_not_awaited()


@pytest.mark.parametrize(
    ("status", "system_only", "member", "allowed"),
    [
        (UserStatus.PENDING, False, True, False),
        (UserStatus.SUSPENDED, False, True, False),
        (UserStatus.ACTIVE, False, False, False),
        (UserStatus.ACTIVE, True, False, True),
        (UserStatus.ACTIVE, False, True, True),
    ],
)
def test_eligibility(session, monkeypatch, status, system_only, member, allowed):
    user = User(id=uuid4(), status=status, is_system_only=system_only)
    principal = Principal(user.id, frozenset({uuid4()} if member else ()), frozenset())
    lookup = AsyncMock(return_value=principal)
    monkeypatch.setattr(auth_module, "principal_for", lookup)
    if allowed:
        assert asyncio.run(eligible(session, user)) is principal
    else:
        with pytest.raises(UnauthorizedError):
            asyncio.run(eligible(session, user))
    if status != UserStatus.ACTIVE:
        lookup.assert_not_awaited()


@pytest.mark.parametrize(
    "case",
    ["invalid_email", "missing_user", "wrong_password", "changed_hash", "deleted_user"],
)
def test_login_rejects_invalid_credentials(session, monkeypatch, case):
    user = User(id=uuid4(), email="a@example.com", password_hash="old")
    lookup = AsyncMock(return_value=None if case == "missing_user" else user)
    monkeypatch.setattr(UserRepository, "get_by_email", lookup)
    monkeypatch.setattr(
        auth_module,
        "check_password",
        AsyncMock(
            return_value=case not in {"invalid_email", "missing_user", "wrong_password"}
        ),
    )
    session.scalar.return_value = (
        None if case == "deleted_user" else User(id=user.id, password_hash="changed")
    )
    with pytest.raises(UnauthorizedError):
        asyncio.run(
            AuthService(session).login(
                "bad" if case == "invalid_email" else user.email, "test-password"
            )
        )
    session.add.assert_not_called()
    if case == "invalid_email":
        lookup.assert_not_awaited()


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "user_missing",
        "wrong_digest",
        "revoked",
        "expired",
        "session_missing",
    ],
)
def test_refresh_rejection(session, case):
    now = datetime.now(UTC)
    user = User(id=uuid4())
    token = "test-refresh-token"
    auth = AuthSession(
        id=uuid4(),
        user_id=user.id,
        refresh_digest=digest_token(token),
        expires_at=now + timedelta(days=1),
    )
    if case == "wrong_digest":
        auth.refresh_digest = digest_token("rotated")
    if case == "revoked":
        auth.revoked_at = now
    if case == "expired":
        auth.expires_at = now - timedelta(seconds=1)
    session.scalar.side_effect = [
        None if case == "missing" else auth,
        None if case == "user_missing" else user,
        None if case == "session_missing" else auth,
    ]
    with pytest.raises(UnauthorizedError):
        asyncio.run(AuthService(session).refresh(token))
    session.add.assert_not_called()


@pytest.mark.parametrize(
    "case",
    ["missing", "expired", "used", "wrong_purpose", "wrong_status", "no_membership"],
)
def test_redeem_rejection(session, monkeypatch, case):
    user = User(
        id=uuid4(),
        status=UserStatus.ACTIVE if case == "wrong_status" else UserStatus.PENDING,
        is_system_only=False,
    )
    action = ActionToken(
        id=uuid4(),
        user_id=user.id,
        purpose="reset" if case == "wrong_purpose" else "invite",
        expires_at=datetime.now(UTC) + timedelta(minutes=10),
    )
    if case == "expired":
        action.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    if case == "used":
        action.used_at = datetime.now(UTC)
    session.scalar.side_effect = [None if case == "missing" else action, user, action]
    monkeypatch.setattr(
        auth_module,
        "principal_for",
        AsyncMock(return_value=Principal(user.id, frozenset(), frozenset())),
    )
    hash_mock = AsyncMock()
    monkeypatch.setattr(auth_module, "password_hash", hash_mock)
    error = (
        ForbiddenError
        if case in {"wrong_status", "no_membership"}
        else UnauthorizedError
    )
    with pytest.raises(error):
        asyncio.run(AuthService(session).redeem("token", "new password", "invite"))
    hash_mock.assert_not_awaited()


def test_permission_resolution_filters_unsafe_grants(session):
    team, other = uuid4(), uuid4()
    user = User(id=uuid4())
    team_role = Role(assignment_scope=RoleAssignmentScope.TEAM, is_system=False)
    global_role = Role(assignment_scope=RoleAssignmentScope.GLOBAL, is_system=False)
    admin_role = Role(
        assignment_scope=RoleAssignmentScope.GLOBAL, key="super_admin", is_system=True
    )
    assigned = UserRole(assignment_scope=RoleAssignmentScope.TEAM, team_id=team)
    global_assignment = UserRole(
        assignment_scope=RoleAssignmentScope.GLOBAL, team_id=None
    )
    result = MagicMock()
    result.all.return_value = [team]
    session.scalars.return_value = result
    session.execute.return_value = [
        (assigned, team_role, "task:read:team"),
        (assigned, team_role, "user:manage:global"),
        (assigned, team_role, "unknown:read:team"),
        (assigned, global_role, "task:read:team"),
        (
            UserRole(assignment_scope=RoleAssignmentScope.TEAM, team_id=other),
            team_role,
            "task:manage:team",
        ),
        (
            UserRole(assignment_scope=RoleAssignmentScope.GLOBAL, team_id=team),
            global_role,
            "user:invite:global",
        ),
        (global_assignment, admin_role, "role:manage:global"),
    ]
    principal = asyncio.run(principal_for(session, user))
    assert principal.memberships == frozenset({team})
    assert principal.grants == frozenset(
        {Grant("task:read:team", team), Grant("role:manage:global", None)}
    )
    assert principal.system_admin
    assert not principal.allows("task:read", team_id=other)
    assert not principal.allows("user:manage")


def test_unit_of_work_translates_integrity_error(session):
    transaction = session.begin.return_value
    transaction.__aexit__.return_value = False

    async def verify():
        operation = unit_of_work(session)
        assert await anext(operation) is session
        with pytest.raises(ConflictError):
            await operation.athrow(
                IntegrityError("insert", {}, Exception("constraint"))
            )

    asyncio.run(verify())
    transaction.__aexit__.assert_awaited_once()


@pytest.fixture
def github_opener(monkeypatch):
    opener = MagicMock()
    monkeypatch.setattr(github_client, "build_opener", lambda *_: opener)
    monkeypatch.delenv("ENGOPS_GITHUB_TOKEN", raising=False)
    return opener


def github_response(payload, link=""):
    response = MagicMock()
    response.__enter__.return_value = response
    response.read.return_value = json.dumps(payload).encode()
    response.headers = {"Link": link}
    return response


def test_github_pagination_and_truncation(github_opener, monkeypatch):
    monkeypatch.setenv("ENGOPS_GITHUB_TOKEN", "synthetic-test-token")
    item = {
        "number": 1,
        "title": "a" * (TITLE_MAX_LENGTH + 1),
        "state": "open",
        "updated_at": "2026-01-01T00:00:00Z",
    }
    github_opener.open.side_effect = [
        github_response([item], '<next>; rel="next"'),
        github_response([{**item, "number": 2, "pull_request": {}}]),
    ]
    items = github_client.fetch_items("owner", "repo")
    assert [i.number for i in items] == [1, 2]
    assert len(items[0].title) == TITLE_MAX_LENGTH
    assert items[1].pull_request == {}
    first, second = [call.args[0] for call in github_opener.open.call_args_list]
    assert first.get_header("Authorization") == "Bearer synthetic-test-token"
    assert first.full_url.endswith("&page=1")
    assert second.full_url.endswith("&page=2")


@pytest.mark.parametrize(
    "payload", [{}, {"message": "unexpected"}, [{"number": 0}], ["invalid"]]
)
def test_github_malformed_response(github_opener, payload):
    github_opener.open.return_value = github_response(payload)
    with pytest.raises(ServiceUnavailableError):
        github_client.fetch_items("owner", "repo")


def test_github_network_failure(github_opener):
    github_opener.open.side_effect = URLError("offline")
    with pytest.raises(ServiceUnavailableError):
        github_client.fetch_items("owner", "repo")


def test_github_invalid_json(github_opener):
    response = github_response([])
    response.read.return_value = b"not-json"
    github_opener.open.return_value = response
    with pytest.raises(ServiceUnavailableError):
        github_client.fetch_items("owner", "repo")


def test_github_oversized_response(github_opener):
    response = github_response([])
    response.read.return_value = b"x" * (8 * 1024 * 1024 + 1)
    github_opener.open.return_value = response
    with pytest.raises(ServiceUnavailableError):
        github_client.fetch_items("owner", "repo")


def test_github_page_limit(github_opener, monkeypatch):
    monkeypatch.setattr(github_client, "GITHUB_MAX_PAGES", 2)
    github_opener.open.return_value = github_response([], '<next>; rel="next"')
    with pytest.raises(ServiceUnavailableError):
        github_client.fetch_items("owner", "repo")
    assert github_opener.open.call_count == 2


@pytest.mark.parametrize("owner", ["..", "invalid/name"])
def test_github_invalid_repository(github_opener, owner):
    with pytest.raises(BadRequestError):
        github_client.fetch_items(owner, "repo")
    github_opener.open.assert_not_called()


def test_login_persists_only_token_digests(session, monkeypatch):
    user = User(
        id=uuid4(),
        email="a@example.com",
        password_hash="stored-hash",
        status=UserStatus.ACTIVE,
        is_system_only=True,
    )
    session.scalar.return_value = user
    monkeypatch.setattr(UserRepository, "get_by_email", AsyncMock(return_value=user))
    monkeypatch.setattr(auth_module, "check_password", AsyncMock(return_value=True))
    monkeypatch.setattr(
        auth_module,
        "principal_for",
        AsyncMock(return_value=Principal(user.id, frozenset(), frozenset())),
    )
    pair = asyncio.run(AuthService(session).login(user.email, "test-password"))
    stored = session.add.call_args_list[0].args[0]
    assert isinstance(stored, AuthSession)
    assert stored.user_id == user.id
    assert stored.access_digest == digest_token(pair.access_token)
    assert stored.refresh_digest == digest_token(pair.refresh_token)
    assert stored.access_digest != pair.access_token
    assert stored.access_expires_at < stored.expires_at


def test_refresh_rotates_both_tokens(session, monkeypatch):
    user = User(id=uuid4(), status=UserStatus.ACTIVE, is_system_only=True)
    auth = AuthSession(
        id=uuid4(),
        user_id=user.id,
        access_digest=digest_token("old-access"),
        refresh_digest=digest_token("old-refresh"),
        expires_at=datetime.now(UTC) + timedelta(minutes=2),
    )
    session.scalar.side_effect = [auth, user, auth]
    monkeypatch.setattr(
        auth_module,
        "principal_for",
        AsyncMock(return_value=Principal(user.id, frozenset(), frozenset())),
    )
    pair = asyncio.run(AuthService(session).refresh("old-refresh"))
    assert auth.refresh_digest == digest_token(pair.refresh_token)
    assert auth.access_digest == digest_token(pair.access_token)
    assert auth.refresh_digest != digest_token("old-refresh")
    assert auth.access_digest != digest_token("old-access")
    assert auth.access_expires_at <= auth.expires_at


@pytest.mark.parametrize("purpose", ["invite", "reset"])
def test_redeem_consumes_token_and_revokes_sessions(session, monkeypatch, purpose):
    user = User(
        id=uuid4(),
        status=UserStatus.PENDING if purpose == "invite" else UserStatus.ACTIVE,
        is_system_only=False,
    )
    action = ActionToken(
        id=uuid4(),
        user_id=user.id,
        purpose=purpose,
        expires_at=datetime.now(UTC) + timedelta(minutes=2),
    )
    session.scalar.side_effect = [action, user, action]
    monkeypatch.setattr(
        auth_module,
        "principal_for",
        AsyncMock(return_value=Principal(user.id, frozenset({uuid4()}), frozenset())),
    )
    monkeypatch.setattr(
        auth_module, "password_hash", AsyncMock(return_value="new-stored-hash")
    )
    asyncio.run(AuthService(session).redeem("synthetic-token", "new-password", purpose))
    assert user.status is UserStatus.ACTIVE
    assert user.password_hash == "new-stored-hash"
    assert action.used_at is not None
    assert "UPDATE auth_sessions" in str(session.execute.call_args.args[0])


def test_issue_action_rejects_invalid_purpose(session):
    with pytest.raises(BadRequestError):
        asyncio.run(AuthService(session).issue_action(User(id=uuid4()), "unknown"))
    session.execute.assert_not_awaited()
    session.add.assert_not_called()
