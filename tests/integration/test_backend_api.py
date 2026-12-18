"""End-to-end smoke test; run only against the disposable integration database."""

import asyncio
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.core.config import Settings
from app.db.config import DatabaseSettings
from app.db.engine import build_database_engine
from app.main import create_app
from app.modules.auth.bootstrap import bootstrap

pytestmark = pytest.mark.integration


def test_backend_workflow(integration_settings: DatabaseSettings) -> None:
    config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    config.attributes["configure_logging"] = False
    config.attributes["database_settings"] = integration_settings

    async def guard() -> None:
        assert integration_settings.db == "engops_test"
        assert integration_settings.port == 5434
        engine = build_database_engine(integration_settings)
        try:
            async with engine.connect() as connection:
                row = (
                    await connection.execute(
                        text("SELECT current_database(), current_user")
                    )
                ).one()
                assert tuple(row) == ("engops_test", "engops_test")
        finally:
            await engine.dispose()

    async def workflow() -> None:
        await bootstrap(
            "admin@example.com",
            "Test administrator password!",
            settings=integration_settings,
        )
        app = create_app(
            Settings(_env_file=None, app_env="testing"),
            database_settings=integration_settings,
        )
        async with (
            app.router.lifespan_context(app),
            AsyncClient(
                transport=ASGITransport(app=app),
                base_url="http://test",
            ) as client,
        ):

            async def call(
                method: str,
                path: str,
                payload: dict | None = None,
                token: str | None = None,
                expected: int = 200,
            ):
                headers = {"Authorization": f"Bearer {token}"} if token else {}
                response = await client.request(
                    method, "/api/v1" + path, json=payload, headers=headers
                )
                assert response.status_code == expected, response.text
                return response.json().get("data")

            credentials = await call(
                "POST",
                "/auth/login",
                {
                    "email": "admin@example.com",
                    "password": "Test administrator password!",
                },
            )
            admin = credentials["access_token"]
            backend = await call(
                "POST", "/teams", {"name": "Backend", "slug": "backend"}, admin, 201
            )
            frontend = await call(
                "POST",
                "/teams",
                {"name": "Frontend", "slug": "frontend"},
                admin,
                201,
            )
            invite = await call(
                "POST",
                "/users",
                {"email": "engineer@example.com", "team_id": backend["id"]},
                admin,
                201,
            )
            user = invite["user"]
            assert "password_hash" not in user
            roles = await call("GET", "/roles", token=admin)
            role = next(r for r in roles if r["key"] == "engineer")
            await call(
                "POST",
                f"/users/{user['id']}/roles",
                {"role_id": role["id"], "team_id": backend["id"]},
                admin,
                201,
            )
            await call(
                "POST",
                "/auth/activate",
                {
                    "token": invite["activation_token"],
                    "password": "Test engineer password!",
                },
            )
            engineer_credentials = await call(
                "POST",
                "/auth/login",
                {
                    "email": "engineer@example.com",
                    "password": "Test engineer password!",
                },
            )
            engineer = engineer_credentials["access_token"]
            project = await call(
                "POST",
                "/projects",
                {"team_id": backend["id"], "name": "API"},
                admin,
                201,
            )
            other = await call(
                "POST",
                "/projects",
                {"team_id": frontend["id"], "name": "UI"},
                admin,
                201,
            )
            task = await call(
                "POST",
                f"/projects/{project['id']}/tasks",
                {"title": "Implement endpoint", "assignee_id": user["id"]},
                admin,
                201,
            )
            await call("GET", f"/projects/{other['id']}", token=engineer, expected=403)
            await call(
                "POST",
                "/roles",
                {
                    "key": "escalation",
                    "name": "Escalation",
                    "assignment_scope": "global",
                },
                engineer,
                403,
            )
            await call(
                "PATCH", f"/tasks/{task['id']}/status", {"status": "done"}, engineer
            )
            snapshot = await call(
                "GET", f"/projects/{project['id']}/snapshot", token=engineer
            )
            assert snapshot["completed_tasks"] == 1
            assert snapshot["completion_percent"] == 100.0
            rotated = await call(
                "POST",
                "/auth/refresh",
                {"token": engineer_credentials["refresh_token"]},
            )
            await call("GET", "/auth/me", token=engineer, expected=401)
            await call(
                "POST",
                "/auth/refresh",
                {"token": engineer_credentials["refresh_token"]},
                expected=401,
            )
            await call("POST", "/auth/logout", token=rotated["access_token"])
            await call("GET", "/auth/me", token=rotated["access_token"], expected=401)

    asyncio.run(guard(), loop_factory=asyncio.SelectorEventLoop)
    # Destructive by design, ONLY after confirming the dedicated test database.
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    try:
        asyncio.run(workflow(), loop_factory=asyncio.SelectorEventLoop)
    finally:
        command.downgrade(config, "base")
        command.upgrade(config, "head")
