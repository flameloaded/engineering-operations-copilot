"""End-to-end tests for the persistent AI conversation API."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient, Response
from langchain_core.messages import AIMessage
from pydantic import SecretStr
from sqlalchemy import select, text

from app.ai.config import AISettings
from app.ai.conversations.models import (
    AIConversation,
    AIConversationMessage,
)
from app.ai.schemas import EngineeringAIResponse
from app.core.config import Settings
from app.db.config import DatabaseSettings
from app.db.engine import build_database_engine
from app.main import create_app
from app.modules.auth.bootstrap import bootstrap
from app.shared.constants import (
    AI_CONVERSATION_DELETE_AUDIT_ACTION,
    AI_CONVERSATION_RENAME_AUDIT_ACTION,
    AI_CONVERSATION_RETENTION_DAYS,
    AI_ENGINEERING_PROMPT_VERSION,
    API_PREFIX,
)

pytestmark = pytest.mark.integration


async def verify_disposable_database(
    settings: DatabaseSettings,
) -> None:
    """Prevent destructive tests against an unexpected database."""

    if (
        settings.host != "127.0.0.1"
        or settings.port != 5434
        or settings.db != "engops_test"
        or settings.user != "engops_test"
    ):
        raise RuntimeError(
            "Conversation API tests require the disposable test database."
        )

    engine = build_database_engine(settings)

    try:
        async with engine.connect() as connection:
            result = await connection.execute(
                text("SELECT current_database(), current_user")
            )

            database_name, database_user = result.one()

            if database_name != "engops_test" or database_user != "engops_test":
                raise RuntimeError("Connected to an unexpected database.")

    finally:
        await engine.dispose()


def test_ai_conversation_api_workflow(
    integration_settings: DatabaseSettings,
) -> None:
    """Verify the complete authenticated conversation lifecycle."""

    config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))

    config.attributes["configure_logging"] = False
    config.attributes["database_settings"] = integration_settings

    async def workflow() -> None:
        # -----------------------------------------
        # 1. Provision a test administrator.
        # -----------------------------------------

        admin_email = "conversation-admin@example.com"
        admin_password = "Test administrator password!"

        engineer_password = "Test engineer password!"

        await bootstrap(
            admin_email,
            admin_password,
            settings=integration_settings,
        )

        # -----------------------------------------
        # 2. Configure a controlled AI provider.
        # -----------------------------------------

        ai_settings = AISettings(
            _env_file=None,
            enabled=True,
            model_name="test-model",
            api_key=SecretStr("test-only-api-key"),
        )

        ai_response = EngineeringAIResponse(
            summary="No engineering tasks are available.",
            findings=[],
            risks=[],
            recommendations=[],
            limitations=[],
        )

        provider_result = {
            "raw": AIMessage(
                content="",
                usage_metadata={
                    "input_tokens": 300,
                    "output_tokens": 50,
                    "total_tokens": 350,
                },
            ),
            "parsed": ai_response,
            "parsing_error": None,
        }

        structured_model = MagicMock()

        structured_model.ainvoke = AsyncMock(
            return_value=provider_result,
        )

        model = MagicMock()

        model.with_structured_output.return_value = structured_model

        # -----------------------------------------
        # 3. Create the real FastAPI application.
        # -----------------------------------------

        application = create_app(
            Settings(
                _env_file=None,
                app_env="testing",
            ),
            database_settings=integration_settings,
        )

        async with (
            application.router.lifespan_context(application),
            AsyncClient(
                transport=ASGITransport(app=application),
                base_url="http://testserver",
            ) as client,
        ):

            async def call(
                method: str,
                path: str,
                *,
                payload: dict[str, object] | None = None,
                token: str | None = None,
                params: dict[str, str | int] | None = None,
                expected: int = 200,
            ) -> Response:
                """Send a request and verify its HTTP status."""

                headers = (
                    {"Authorization": f"Bearer {token}"} if token is not None else {}
                )

                response = await client.request(
                    method,
                    API_PREFIX + path,
                    json=payload,
                    params=params,
                    headers=headers,
                )

                assert response.status_code == expected, (
                    f"{method} {path}: "
                    f"expected {expected}, "
                    f"received {response.status_code}"
                )

                return response

            # -----------------------------------------
            # 4. Authenticate the administrator.
            # -----------------------------------------

            login = await call(
                "POST",
                "/auth/login",
                payload={
                    "email": admin_email,
                    "password": admin_password,
                },
            )

            admin_token = login.json()["data"]["access_token"]

            # -----------------------------------------
            # 5. Create an engineering team.
            # -----------------------------------------

            result = await call(
                "POST",
                "/teams",
                payload={
                    "name": "Engineering API Test Team",
                    "slug": "engineering-api-test",
                },
                token=admin_token,
                expected=201,
            )

            team_id = result.json()["data"]["id"]

            # -----------------------------------------
            # 6. Retrieve the engineer role.
            # -----------------------------------------

            result = await call(
                "GET",
                "/roles",
                token=admin_token,
            )

            engineer_role = next(
                role for role in result.json()["data"] if role["key"] == "engineer"
            )

            role_id = engineer_role["id"]

            async def invite_engineer(
                email: str,
            ) -> tuple[str, str, str]:
                """Invite, activate and authenticate an engineer."""

                invite = await call(
                    "POST",
                    "/users",
                    payload={
                        "email": email,
                        "team_id": team_id,
                    },
                    token=admin_token,
                    expected=201,
                )

                invitation = invite.json()["data"]

                user_id = invitation["user"]["id"]

                assignment = await call(
                    "POST",
                    f"/users/{user_id}/roles",
                    payload={
                        "role_id": role_id,
                        "team_id": team_id,
                    },
                    token=admin_token,
                    expected=201,
                )

                assignment_id = assignment.json()["data"]["id"]

                await call(
                    "POST",
                    "/auth/activate",
                    payload={
                        "token": invitation["activation_token"],
                        "password": engineer_password,
                    },
                )

                credentials = await call(
                    "POST",
                    "/auth/login",
                    payload={
                        "email": email,
                        "password": engineer_password,
                    },
                )

                access_token = credentials.json()["data"]["access_token"]

                return user_id, assignment_id, access_token

            # -----------------------------------------
            # 7. Create two engineers in the same team.
            # -----------------------------------------

            owner_id, owner_assignment_id, owner_token = await invite_engineer(
                "conversation-owner@example.com",
            )

            _, _, other_token = await invite_engineer(
                "another-engineer@example.com",
            )

            # -----------------------------------------
            # 8. Create two engineering projects.
            # -----------------------------------------

            result = await call(
                "POST",
                "/projects",
                payload={
                    "team_id": team_id,
                    "name": "Engineering API Project",
                },
                token=admin_token,
                expected=201,
            )

            project_id = result.json()["data"]["id"]

            result = await call(
                "POST",
                "/projects",
                payload={
                    "team_id": team_id,
                    "name": "Another Engineering Project",
                },
                token=admin_token,
                expected=201,
            )

            other_project_id = result.json()["data"]["id"]

            collection_path = f"/projects/{project_id}/ai/conversations"

            # Replace only the external AI provider and
            # use controlled AI settings.
            with (
                patch(
                    "app.ai.service.get_ai_settings",
                    return_value=ai_settings,
                ),
                patch(
                    "app.ai.service.create_chat_model",
                    return_value=model,
                ),
            ):
                # -----------------------------------------
                # 9. Verify authentication requirements.
                # -----------------------------------------

                await call(
                    "POST",
                    collection_path,
                    payload={
                        "question": "Analyze deployment status.",
                    },
                    expected=401,
                )

                await call(
                    "GET",
                    collection_path,
                    expected=401,
                )

                structured_model.ainvoke.assert_not_awaited()

                # -----------------------------------------
                # 10. Start an AI conversation.
                # -----------------------------------------

                result = await call(
                    "POST",
                    collection_path,
                    payload={
                        "question": "Analyze deployment status.",
                    },
                    token=owner_token,
                    expected=201,
                )

                created = result.json()["data"]

                conversation_id = created["conversation_id"]

                assert created["response"] == (ai_response.model_dump(mode="json"))

                assert result.headers["Cache-Control"] == ("no-store")

                conversation_path = f"{collection_path}/{conversation_id}"

                messages_path = f"{conversation_path}/messages"

                # -----------------------------------------
                # 11. Continue the existing conversation.
                # -----------------------------------------

                result = await call(
                    "POST",
                    messages_path,
                    payload={
                        "question": "What should we do next?",
                    },
                    token=owner_token,
                    expected=201,
                )

                assert result.json()["data"]["conversation_id"] == conversation_id

                assert structured_model.ainvoke.await_count == 2

                # -----------------------------------------
                # 12. Retrieve the conversation collection.
                # -----------------------------------------

                result = await call(
                    "GET",
                    collection_path,
                    token=owner_token,
                )

                conversations = result.json()["data"]["items"]

                assert len(conversations) == 1

                assert conversations[0]["id"] == (conversation_id)

                # -----------------------------------------
                # 13. Retrieve conversation metadata.
                # -----------------------------------------

                result = await call(
                    "GET",
                    conversation_path,
                    token=owner_token,
                )

                original = result.json()["data"]

                assert original["revision"] == 2

                # -----------------------------------------
                # 14. Verify message pagination.
                # -----------------------------------------

                result = await call(
                    "GET",
                    messages_path,
                    token=owner_token,
                    params={"limit": 2},
                )

                first_page = result.json()["data"]

                assert [
                    message["sequence_number"] for message in first_page["items"]
                ] == [1, 2]

                assert first_page["next_after_sequence"] == 2

                result = await call(
                    "GET",
                    messages_path,
                    token=owner_token,
                    params={
                        "after_sequence": 2,
                        "limit": 3,
                    },
                )

                second_page = result.json()["data"]

                assert [
                    message["sequence_number"] for message in second_page["items"]
                ] == [3, 4]

                assert second_page["next_after_sequence"] is None

                # Verify trusted assistant metadata.
                assistant = first_page["items"][1]

                assert assistant["role"] == "assistant"

                assert assistant["model_name"] == "test-model"

                assert assistant["prompt_version"] == (AI_ENGINEERING_PROMPT_VERSION)

                assert assistant["input_tokens"] == 300

                assert assistant["output_tokens"] == 50

                # Verify administrator-only AI usage reporting.

                usage_path = "/ai/usage"

                await call(
                    "GET",
                    usage_path,
                    expected=401,
                )

                await call(
                    "GET",
                    usage_path,
                    token=owner_token,
                    expected=403,
                )

                result = await call(
                    "GET",
                    usage_path,
                    token=admin_token,
                    params={"days": 7},
                )

                usage = result.json()["data"]

                assert usage["days"] == 7
                assert usage["assistant_messages"] == 2

                assert usage["messages_with_input_tokens"] == 2
                assert usage["messages_with_output_tokens"] == 2
                assert usage["messages_with_complete_usage"] == 2

                assert usage["known_input_tokens"] == 600
                assert usage["known_output_tokens"] == 100
                assert usage["total_known_tokens"] == 700

                assert result.headers["Cache-Control"] == "no-store"

                assert "content" not in usage
                assert "owner_id" not in usage

                # -----------------------------------------
                # Evaluate incomplete AI usage metadata.
                # -----------------------------------------

                session_factory = application.state.db_session_factory

                second_assistant_id = UUID(second_page["items"][1]["id"])

                async with session_factory.begin() as session:
                    second_message = await session.get(
                        AIConversationMessage,
                        second_assistant_id,
                    )

                    assert second_message is not None

                    original_created_at = second_message.created_at

                    original_input_tokens = second_message.input_tokens
                    original_output_tokens = second_message.output_tokens

                    second_message.input_tokens = None
                    second_message.output_tokens = 0

                result = await call(
                    "GET",
                    usage_path,
                    token=admin_token,
                    params={"days": 7},
                )

                report = result.json()["data"]

                assert report["assistant_messages"] == 2

                assert report["messages_with_input_tokens"] == 1
                assert report["messages_with_output_tokens"] == 2
                assert report["messages_with_complete_usage"] == 1

                assert report["known_input_tokens"] == 300
                assert report["known_output_tokens"] == 50
                assert report["total_known_tokens"] == 350

                # -----------------------------------------
                # Exclude messages outside the date window.
                # -----------------------------------------

                async with session_factory.begin() as session:
                    second_message = await session.get(
                        AIConversationMessage,
                        second_assistant_id,
                    )

                    assert second_message is not None

                    second_message.created_at = original_created_at - timedelta(days=2)

                result = await call(
                    "GET",
                    usage_path,
                    token=admin_token,
                    params={"days": 1},
                )

                report = result.json()["data"]

                assert report["assistant_messages"] == 1
                assert report["total_known_tokens"] == 350

                # -----------------------------------------
                # Exclude future-dated messages.
                # -----------------------------------------

                async with session_factory.begin() as session:
                    second_message = await session.get(
                        AIConversationMessage,
                        second_assistant_id,
                    )

                    assert second_message is not None

                    second_message.created_at = original_created_at + timedelta(days=1)

                result = await call(
                    "GET",
                    usage_path,
                    token=admin_token,
                    params={"days": 7},
                )

                report = result.json()["data"]

                assert report["assistant_messages"] == 1
                assert report["total_known_tokens"] == 350

                # -----------------------------------------
                # Restore metadata and expire conversation.
                # -----------------------------------------

                async with session_factory.begin() as session:
                    second_message = await session.get(
                        AIConversationMessage,
                        second_assistant_id,
                    )

                    assert second_message is not None

                    second_message.created_at = original_created_at

                    second_message.input_tokens = original_input_tokens
                    second_message.output_tokens = original_output_tokens

                    conversation = await session.get(
                        AIConversation,
                        UUID(conversation_id),
                    )

                    assert conversation is not None

                    original_updated_at = conversation.updated_at

                    conversation.updated_at = datetime.now(UTC) - timedelta(
                        days=AI_CONVERSATION_RETENTION_DAYS + 1
                    )

                result = await call(
                    "GET",
                    usage_path,
                    token=admin_token,
                    params={"days": 7},
                )

                report = result.json()["data"]

                assert report["assistant_messages"] == 0

                assert report["messages_with_input_tokens"] == 0
                assert report["messages_with_output_tokens"] == 0
                assert report["messages_with_complete_usage"] == 0

                assert report["known_input_tokens"] == 0
                assert report["known_output_tokens"] == 0
                assert report["total_known_tokens"] == 0

                # -----------------------------------------
                # Restore conversation before continuing
                # the existing integration workflow.
                # -----------------------------------------

                async with session_factory.begin() as session:
                    conversation = await session.get(
                        AIConversation,
                        UUID(conversation_id),
                    )

                    assert conversation is not None

                    conversation.updated_at = original_updated_at

                await call(
                    "GET",
                    usage_path,
                    token=admin_token,
                    params={"days": 0},
                    expected=422,
                )

                await call(
                    "GET",
                    usage_path,
                    token=admin_token,
                    params={"days": 91},
                    expected=422,
                )

                # -----------------------------------------
                # 15. Search conversation messages.
                # -----------------------------------------

                result = await call(
                    "POST",
                    f"{messages_path}/search",
                    payload={"query": "deployment"},
                    token=owner_token,
                )

                matches = result.json()["data"]["items"]

                assert len(matches) == 1

                assert matches[0]["sequence_number"] == 1

                # -----------------------------------------
                # 16. Rename the conversation.
                # -----------------------------------------

                await call(
                    "PATCH",
                    conversation_path,
                    payload={
                        "title": "Engineering Deployment Review",
                    },
                    token=owner_token,
                )

                result = await call(
                    "GET",
                    conversation_path,
                    token=owner_token,
                )

                renamed = result.json()["data"]

                assert renamed["title"] == ("Engineering Deployment Review")

                assert renamed["revision"] == (original["revision"])

                assert renamed["updated_at"] == (original["updated_at"])

                # -----------------------------------------
                # 17. Verify cross-user isolation.
                # -----------------------------------------

                result = await call(
                    "GET",
                    collection_path,
                    token=other_token,
                )

                assert result.json()["data"]["items"] == []

                await call(
                    "GET",
                    conversation_path,
                    token=other_token,
                    expected=404,
                )

                await call(
                    "GET",
                    messages_path,
                    token=other_token,
                    expected=404,
                )

                await call(
                    "POST",
                    f"{messages_path}/search",
                    payload={"query": "deployment"},
                    token=other_token,
                    expected=404,
                )

                await call(
                    "POST",
                    messages_path,
                    payload={
                        "question": "Read another user's history.",
                    },
                    token=other_token,
                    expected=404,
                )

                await call(
                    "PATCH",
                    conversation_path,
                    payload={"title": "Unauthorised rename"},
                    token=other_token,
                    expected=404,
                )

                await call(
                    "DELETE",
                    conversation_path,
                    token=other_token,
                    expected=404,
                )

                # Administrator access must not bypass
                # private conversation ownership.
                await call(
                    "GET",
                    conversation_path,
                    token=admin_token,
                    expected=404,
                )

                # -----------------------------------------
                # 18. Verify cross-project isolation.
                # -----------------------------------------

                wrong_project_path = (
                    f"/projects/{other_project_id}/ai/conversations/{conversation_id}"
                )

                await call(
                    "GET",
                    wrong_project_path,
                    token=owner_token,
                    expected=404,
                )

                await call(
                    "DELETE",
                    wrong_project_path,
                    token=owner_token,
                    expected=404,
                )

                # -----------------------------------------
                # 18B. Logout during AI generation.
                # -----------------------------------------

                original_token = owner_token

                async def logout_during_generation(messages):
                    await call(
                        "POST",
                        "/auth/logout",
                        token=original_token,
                    )

                    return provider_result

                structured_model.ainvoke.side_effect = logout_during_generation

                try:
                    result = await call(
                        "POST",
                        messages_path,
                        payload={
                            "question": "Analyze after logout.",
                        },
                        token=original_token,
                        expected=401,
                    )

                    assert result.json()["error"]["code"] == ("UNAUTHORIZED")

                finally:
                    structured_model.ainvoke.side_effect = None

                # Confirm the original credential is invalid.
                await call(
                    "GET",
                    conversation_path,
                    token=original_token,
                    expected=401,
                )

                # Authenticate again using a new session.
                result = await call(
                    "POST",
                    "/auth/login",
                    payload={
                        "email": "conversation-owner@example.com",
                        "password": engineer_password,
                    },
                )

                credentials = result.json()["data"]

                owner_token = credentials["access_token"]

                refresh_token = credentials["refresh_token"]

                # Verify that the failed turn was not saved.
                result = await call(
                    "GET",
                    conversation_path,
                    token=owner_token,
                )

                assert result.json()["data"]["revision"] == 2

                # -----------------------------------------
                # 18C. Token refresh during AI generation.
                # -----------------------------------------

                original_token = owner_token

                rotated_token: str | None = None

                async def refresh_during_generation(messages):
                    nonlocal rotated_token

                    result = await call(
                        "POST",
                        "/auth/refresh",
                        payload={
                            "token": refresh_token,
                        },
                    )

                    rotated_token = result.json()["data"]["access_token"]

                    return provider_result

                structured_model.ainvoke.side_effect = refresh_during_generation

                try:
                    result = await call(
                        "POST",
                        messages_path,
                        payload={
                            "question": "Analyze after token rotation.",
                        },
                        token=original_token,
                        expected=401,
                    )

                    assert result.json()["error"]["code"] == ("UNAUTHORIZED")

                finally:
                    structured_model.ainvoke.side_effect = None

                assert rotated_token is not None

                assert rotated_token != original_token

                # The original access token must be invalid.
                await call(
                    "GET",
                    conversation_path,
                    token=original_token,
                    expected=401,
                )

                # Continue using the newly issued credential.
                owner_token = rotated_token

                result = await call(
                    "GET",
                    conversation_path,
                    token=owner_token,
                )

                assert result.json()["data"]["revision"] == 2

                # Neither rejected AI turn should have
                # introduced additional messages.
                result = await call(
                    "GET",
                    messages_path,
                    token=owner_token,
                )

                messages = result.json()["data"]["items"]

                assert [message["sequence_number"] for message in messages] == [
                    1,
                    2,
                    3,
                    4,
                ]

                assert structured_model.ainvoke.await_count == 4

                # -----------------------------------------
                # 19. Revoke GitHub permissions.
                # -----------------------------------------

                result = await call(
                    "GET",
                    f"/roles/{role_id}/permissions",
                    token=admin_token,
                )

                permissions = set(result.json()["data"])

                assert "github:read:team" in permissions

                permissions.remove("github:read:team")

                await call(
                    "PUT",
                    f"/roles/{role_id}/permissions",
                    payload={
                        "codes": sorted(permissions),
                    },
                    token=admin_token,
                )

                # The existing bearer token must not
                # preserve the removed permission.
                result = await call(
                    "GET",
                    collection_path,
                    token=owner_token,
                )

                assert result.json()["data"]["items"] == []

                await call(
                    "GET",
                    conversation_path,
                    token=owner_token,
                    expected=403,
                )

                await call(
                    "GET",
                    messages_path,
                    token=owner_token,
                    expected=403,
                )

                await call(
                    "POST",
                    f"{messages_path}/search",
                    payload={"query": "deployment"},
                    token=owner_token,
                    expected=403,
                )

                await call(
                    "PATCH",
                    conversation_path,
                    payload={"title": "After revocation"},
                    token=owner_token,
                    expected=403,
                )

                await call(
                    "POST",
                    messages_path,
                    payload={
                        "question": "Continue restricted history.",
                    },
                    token=owner_token,
                    expected=403,
                )

                assert structured_model.ainvoke.await_count == 4

                # -----------------------------------------
                # 20. Revoke the owner's entire role.
                # -----------------------------------------

                await call(
                    "DELETE",
                    (f"/users/{owner_id}/roles/{owner_assignment_id}"),
                    token=admin_token,
                )

                await call(
                    "GET",
                    collection_path,
                    token=owner_token,
                    expected=403,
                )

                # -----------------------------------------
                # 21. Delete the owner's private history.
                # -----------------------------------------

                result = await call(
                    "DELETE",
                    conversation_path,
                    token=owner_token,
                    expected=204,
                )

                assert result.content == b""

                assert result.headers["Cache-Control"] == ("no-store")

                # Restore general project permissions so
                # we can verify that deletion persists.
                await call(
                    "POST",
                    f"/users/{owner_id}/roles",
                    payload={
                        "role_id": role_id,
                        "team_id": team_id,
                    },
                    token=admin_token,
                    expected=201,
                )

                await call(
                    "GET",
                    conversation_path,
                    token=owner_token,
                    expected=404,
                )

                await call(
                    "DELETE",
                    conversation_path,
                    token=owner_token,
                    expected=404,
                )

                # -----------------------------------------
                # 22. Inspect the real PostgreSQL records.
                # -----------------------------------------

                factory = application.state.db_session_factory

                async with factory() as session:
                    conversation = await session.get(
                        AIConversation,
                        UUID(conversation_id),
                    )

                    assert conversation is None

                    messages = (
                        await session.scalars(
                            select(AIConversationMessage).where(
                                AIConversationMessage.conversation_id
                                == UUID(conversation_id),
                            )
                        )
                    ).all()

                    assert len(messages) == 0

                # -----------------------------------------
                # 23. Verify audit permissions and records.
                # -----------------------------------------

                await call(
                    "GET",
                    "/audit",
                    token=owner_token,
                    expected=403,
                )

                result = await call(
                    "GET",
                    "/audit",
                    token=admin_token,
                )

                audit_records = [
                    row
                    for row in result.json()["data"]
                    if row["resource_id"] == conversation_id
                ]

                assert len(audit_records) == 2

                assert {row["action"] for row in audit_records} == {
                    AI_CONVERSATION_RENAME_AUDIT_ACTION,
                    AI_CONVERSATION_DELETE_AUDIT_ACTION,
                }

                assert all(row["actor_id"] == owner_id for row in audit_records)

                # Only the two successful conversation
                # turns should invoke the AI provider.
                assert structured_model.ainvoke.await_count == 4

    # -----------------------------------------
    # 24. Guard the database before resetting it.
    # -----------------------------------------

    asyncio.run(
        verify_disposable_database(integration_settings),
        loop_factory=asyncio.SelectorEventLoop,
    )

    command.downgrade(config, "base")
    command.upgrade(config, "head")

    try:
        asyncio.run(
            workflow(),
            loop_factory=asyncio.SelectorEventLoop,
        )

    finally:
        # Leave the disposable database empty but migrated.
        command.downgrade(config, "base")
        command.upgrade(config, "head")
