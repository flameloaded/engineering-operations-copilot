from io import StringIO
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.exceptions import BadRequestError, ForbiddenError
from app.main import create_app
from app.modules.auth.security import (
    digest_token,
    hash_password,
    new_token,
    verify_password,
)
from app.modules.permissions.policy import Grant, Principal
from app.modules.tasks.service import creates_cycle
from app.modules.users.schemas import UserCreate, UserView
from app.modules.users.validators import normalize_email


def test_password_storage() -> None:
    password = "local test password 2026!"
    stored = hash_password(password)
    assert password not in stored
    assert hash_password(password) != stored
    assert verify_password(password, stored)
    assert not verify_password("incorrect password", stored)
    assert not verify_password(password, None)
    assert not verify_password(password, "invalid")
    with pytest.raises(BadRequestError):
        hash_password("short")


def test_token_digests() -> None:
    first, second = new_token(), new_token()
    assert first != second
    assert len(digest_token(first)) == 64
    assert digest_token(first) != first
    assert digest_token(first) == digest_token(first)


@pytest.mark.parametrize(
    "email", ["bad", "a..b@example.com", "a@localhost", "a@-example.com"]
)
def test_invalid_email(email: str) -> None:
    with pytest.raises(BadRequestError):
        normalize_email(email)


def test_canonical_email() -> None:
    assert normalize_email("  ENGINEER@Example.COM ") == "engineer@example.com"


def test_team_scope_does_not_leak() -> None:
    backend, frontend, user = uuid4(), uuid4(), uuid4()
    actor = Principal(
        user,
        frozenset({backend, frontend}),
        frozenset(
            {
                Grant("task:manage:team", backend),
                Grant("user:manage:global", backend),
                Grant("task:update:own", backend),
            }
        ),
    )
    assert actor.allows("task:manage", team_id=backend)
    assert not actor.allows("task:manage", team_id=frontend)
    assert not actor.allows("user:manage")
    assert actor.allows("task:update", team_id=backend, owner_id=user)
    assert not actor.allows("task:update", team_id=backend, owner_id=uuid4())
    assert not actor.allows("task:update", team_id=frontend, owner_id=user)
    with pytest.raises(ForbiddenError):
        actor.require("task:manage", team_id=frontend)
    with pytest.raises(ForbiddenError):
        actor.require_admin()


def test_inactive_membership_denies_team_grants() -> None:
    team = uuid4()
    actor = Principal(
        uuid4(), frozenset(), frozenset({Grant("project:read:team", team)})
    )
    assert not actor.allows("project:read", team_id=team)


def test_global_permission_and_admin_flag_are_distinct() -> None:
    actor = Principal(
        uuid4(), frozenset(), frozenset({Grant("user:read:global", None)})
    )
    assert actor.allows("user:read")
    assert not actor.allows("user:invite")
    assert not actor.system_admin


def test_dependency_cycle() -> None:
    a, b, c, d = uuid4(), uuid4(), uuid4(), uuid4()
    edges = [(a, b), (b, c)]
    assert creates_cycle(edges, c, a)
    assert creates_cycle(edges, a, a)
    assert not creates_cycle(edges, c, d)


def test_public_user_schema_excludes_secrets() -> None:
    assert "password_hash" not in UserView.model_fields
    with pytest.raises(ValidationError):
        UserCreate(email="a@example.com", team_id=uuid4(), is_system_only=True)


def test_api_contract() -> None:
    app = create_app()
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        schema = client.get("/openapi.json").json()
        paths = schema["paths"]
        assert "/api/v1/auth/login" in paths
        assert "/api/v1/projects/{project_id}/snapshot" in paths
        assert not any("mfa" in path for path in paths)
        assert paths["/api/v1/users"]["get"]["security"]


def test_backend_migration_sql() -> None:
    config = Config(
        str(Path(__file__).resolve().parents[2] / "alembic.ini"),
        output_buffer=StringIO(),
    )
    config.attributes["configure_logging"] = False
    command.upgrade(config, "0002:0003", sql=True)
    sql = config.output_buffer.getvalue()
    for table in (
        "auth_sessions",
        "action_tokens",
        "audit_logs",
        "projects",
        "sprints",
        "tasks",
        "task_dependencies",
        "github_repositories",
        "github_items",
    ):
        assert f"CREATE TABLE {table} (" in sql
