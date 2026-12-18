from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.ai.conversations.dependencies import (
    get_conversation_store,
    get_copilot_service,
    get_generation_limiter,
)
from app.ai.conversations.enums import MessageRole
from app.ai.conversations.rate_limit import AIGenerationLimiter
from app.ai.conversations.repository import (
    PostgresConversationStore,
)
from app.ai.conversations.schemas import (
    ConversationMessage,
    ConversationRename,
    ConversationSummary,
)
from app.ai.exceptions import (
    AIConfigurationError,
    AIConversationConflictError,
    AIDisabledError,
    AIExecutionError,
    AIInvalidEvidenceError,
    AIResponseValidationError,
)
from app.ai.schemas import (
    EngineeringAIResponse,
    EngineeringConversationResponse,
    EngineeringQuestion,
)
from app.ai.service import EngineeringCopilotService
from app.core.exceptions import (
    AppError,
    ForbiddenError,
    NotFoundError,
)
from app.main import create_app
from app.modules.auth.dependencies import (
    get_generation_principal,
)
from app.modules.permissions.policy import Principal
from app.shared.constants import (
    AI_CONVERSATION_MAX_MESSAGES,
    AI_CONVERSATION_MAX_OFFSET,
    AI_CONVERSATION_SEARCH_MAX_LENGTH,
    AI_GENERATION_MAX_REQUESTS,
    API_PREFIX,
    HTTP_CACHE_CONTROL_HEADER,
    HTTP_CACHE_CONTROL_NO_STORE,
    PAGE_SIZE,
    TITLE_MAX_LENGTH,
)


class UnitGenerationLimiter:
    """Use an asynchronous test adapter without a database."""

    def __init__(self) -> None:
        self._limiter = AIGenerationLimiter()

    @asynccontextmanager
    async def acquire(
        self,
        user_id: UUID,
    ) -> AsyncIterator[None]:
        with self._limiter.acquire(user_id):
            yield


@pytest.fixture
def conversation_api() -> Iterator[tuple[TestClient, Mock, Mock, Mock]]:
    """Provide a test API without live AI or database requests."""

    application = create_app()

    principal = Mock(spec=Principal)
    principal.user_id = uuid4()

    store = Mock(
        spec=PostgresConversationStore,
    )

    service = Mock(
        spec=EngineeringCopilotService,
    )

    service.analyze_conversation.return_value = EngineeringConversationResponse(
        conversation_id=uuid4(),
        response=EngineeringAIResponse(
            summary="Project analysis completed.",
            findings=[],
            risks=[],
            recommendations=[],
            limitations=[],
        ),
    )

    application.dependency_overrides[get_generation_principal] = lambda: principal

    application.dependency_overrides[get_conversation_store] = lambda: store

    application.dependency_overrides[get_copilot_service] = lambda: service

    limiter = UnitGenerationLimiter()
    application.dependency_overrides[get_generation_limiter] = lambda: limiter

    with TestClient(application) as client:
        yield client, service, store, principal


def test_start_conversation(
    conversation_api: tuple[TestClient, Mock, Mock, Mock],
) -> None:
    """Start a conversation using the authenticated principal."""

    client, service, store, principal = conversation_api

    project_id = uuid4()

    payload = {
        "question": "What are the current project risks?",
    }

    response = client.post(
        f"{API_PREFIX}/projects/{project_id}/ai/conversations",
        json=payload,
    )

    assert response.status_code == 201
    assert response.json()["success"] is True
    assert response.headers["Cache-Control"] == "no-store"

    service.analyze_conversation.assert_awaited_once_with(
        actor=principal,
        project_id=project_id,
        question=EngineeringQuestion(**payload),
        store=store,
        conversation_id=None,
    )


def test_continue_conversation(
    conversation_api: tuple[TestClient, Mock, Mock, Mock],
) -> None:
    """Reuse the requested conversation identifier."""

    client, service, store, principal = conversation_api

    project_id = uuid4()

    conversation_id = service.analyze_conversation.return_value.conversation_id

    payload = {
        "question": "Which risk should we address first?",
    }

    path = (
        f"{API_PREFIX}/projects/{project_id}/ai/conversations"
        f"/{conversation_id}/messages"
    )

    response = client.post(
        path,
        json=payload,
    )

    assert response.status_code == 201

    assert response.json()["data"]["conversation_id"] == str(
        conversation_id,
    )

    assert response.headers["Cache-Control"] == "no-store"

    service.analyze_conversation.assert_awaited_once_with(
        actor=principal,
        project_id=project_id,
        question=EngineeringQuestion(**payload),
        store=store,
        conversation_id=conversation_id,
    )


def test_conversation_requires_authentication() -> None:
    """Reject a request without an access token."""

    application = create_app()

    project_id = uuid4()

    with TestClient(application) as client:
        response = client.post(
            f"{API_PREFIX}/projects/{project_id}/ai/conversations",
            json={
                "question": "What is the project status?",
            },
        )

    assert response.status_code == 401


@pytest.mark.parametrize(
    "payload",
    [
        {"question": ""},
        {
            "question": "Project status",
            "owner_id": "unauthorised-owner",
        },
        {
            "question": "Project status",
            "context": "Untrusted context",
        },
    ],
)
def test_invalid_conversation_payload(
    conversation_api: tuple[TestClient, Mock, Mock, Mock],
    payload: dict[str, str],
) -> None:
    """Reject invalid questions and unexpected client fields."""

    client, service, _, _ = conversation_api

    project_id = uuid4()

    response = client.post(
        f"{API_PREFIX}/projects/{project_id}/ai/conversations",
        json=payload,
    )

    assert response.status_code == 422

    service.analyze_conversation.assert_not_awaited()


def test_unavailable_conversation(
    conversation_api: tuple[TestClient, Mock, Mock, Mock],
) -> None:
    """Do not return an AI response for inaccessible history."""

    client, service, _, _ = conversation_api

    project_id = uuid4()
    conversation_id = uuid4()

    service.analyze_conversation.side_effect = NotFoundError()

    path = (
        f"{API_PREFIX}/projects/{project_id}/ai/conversations"
        f"/{conversation_id}/messages"
    )

    response = client.post(
        path,
        json={"question": "Show previous risks."},
    )

    assert response.status_code == 404

    service.analyze_conversation.assert_awaited_once()


def test_conversation_api_rate_limit(
    conversation_api: tuple[TestClient, Mock, Mock, Mock],
) -> None:
    """Reject excessive API requests before invoking the service."""

    client, service, _, _ = conversation_api

    project_id = uuid4()

    path = f"{API_PREFIX}/projects/{project_id}/ai/conversations"

    for _ in range(AI_GENERATION_MAX_REQUESTS):
        response = client.post(
            path,
            json={"question": "What is the project status?"},
        )

        assert response.status_code == 201

    response = client.post(
        path,
        json={"question": "What is the project status?"},
    )

    assert response.status_code == 429

    assert "Retry-After" in response.headers

    assert service.analyze_conversation.await_count == AI_GENERATION_MAX_REQUESTS


def _sample_conversation(project_id: UUID) -> ConversationSummary:
    now = datetime.now(UTC)

    return ConversationSummary(
        id=uuid4(),
        project_id=project_id,
        title="Project risk analysis",
        revision=3,
        created_at=now,
        updated_at=now,
    )


def _sample_message(conversation_id: UUID) -> ConversationMessage:
    return ConversationMessage(
        id=uuid4(),
        conversation_id=conversation_id,
        role=MessageRole.USER,
        content="Deployment blocker identified.",
        sequence_number=5,
        structured_response=None,
        model_name=None,
        prompt_version=None,
        input_tokens=None,
        output_tokens=None,
        created_at=datetime.now(UTC),
    )


@pytest.mark.parametrize(
    ("limit", "expected_next_offset"),
    [(1, 6), (2, None)],
)
def test_list_conversations_pagination(
    conversation_api: tuple[TestClient, Mock, Mock, Mock],
    limit: int,
    expected_next_offset: int | None,
) -> None:
    client, service, store, principal = conversation_api

    project_id = uuid4()
    conversation = _sample_conversation(project_id)

    store.list_conversations.return_value = [conversation]

    response = client.get(
        f"{API_PREFIX}/projects/{project_id}/ai/conversations",
        params={"offset": 5, "limit": limit},
    )

    assert response.status_code == 200

    data = response.json()["data"]

    assert data["items"][0]["id"] == str(conversation.id)
    assert data["offset"] == 5
    assert data["limit"] == limit
    assert data["next_offset"] == expected_next_offset
    assert response.headers["Cache-Control"] == "no-store"

    store.list_conversations.assert_awaited_once_with(
        actor=principal,
        project_id=project_id,
        offset=5,
        limit=limit,
    )

    service.analyze_conversation.assert_not_awaited()


def test_get_conversation(
    conversation_api: tuple[TestClient, Mock, Mock, Mock],
) -> None:
    client, service, store, principal = conversation_api

    project_id = uuid4()
    conversation = _sample_conversation(project_id)

    store.get_conversation.return_value = conversation

    response = client.get(
        f"{API_PREFIX}/projects/{project_id}/ai/conversations/{conversation.id}",
    )

    assert response.status_code == 200
    assert response.json()["data"]["id"] == str(conversation.id)
    assert response.headers["Cache-Control"] == "no-store"

    store.get_conversation.assert_awaited_once_with(
        actor=principal,
        project_id=project_id,
        conversation_id=conversation.id,
    )

    service.analyze_conversation.assert_not_awaited()


def test_list_conversation_messages(
    conversation_api: tuple[TestClient, Mock, Mock, Mock],
) -> None:
    client, service, store, principal = conversation_api

    project_id = uuid4()
    conversation_id = uuid4()

    message = _sample_message(conversation_id)

    store.list_messages.return_value = [message]

    response = client.get(
        f"{API_PREFIX}/projects/{project_id}/ai/conversations"
        f"/{conversation_id}/messages",
        params={"after_sequence": 4, "limit": 1},
    )

    assert response.status_code == 200

    data = response.json()["data"]

    assert data["items"][0]["content"] == message.content
    assert data["after_sequence"] == 4
    assert data["limit"] == 1
    assert data["next_after_sequence"] == 5
    assert response.headers["Cache-Control"] == "no-store"

    store.list_messages.assert_awaited_once_with(
        actor=principal,
        project_id=project_id,
        conversation_id=conversation_id,
        after_sequence=4,
        limit=1,
    )

    service.analyze_conversation.assert_not_awaited()


def test_search_conversation_messages(
    conversation_api: tuple[TestClient, Mock, Mock, Mock],
) -> None:
    client, service, store, principal = conversation_api

    project_id = uuid4()
    conversation_id = uuid4()

    message = _sample_message(conversation_id)

    store.search_messages.return_value = [message]

    response = client.post(
        f"{API_PREFIX}/projects/{project_id}/ai/conversations"
        f"/{conversation_id}/messages/search",
        params={"after_sequence": 4, "limit": 2},
        json={"query": " deployment "},
    )

    assert response.status_code == 200

    data = response.json()["data"]

    assert data["items"][0]["content"] == message.content
    assert data["next_after_sequence"] is None
    assert response.headers["Cache-Control"] == "no-store"

    store.search_messages.assert_awaited_once_with(
        actor=principal,
        project_id=project_id,
        conversation_id=conversation_id,
        query="deployment",
        after_sequence=4,
        limit=2,
    )

    service.analyze_conversation.assert_not_awaited()


READ_OPERATIONS = [
    ("GET", "", None, "list_conversations"),
    (
        "GET",
        "/{conversation_id}",
        None,
        "get_conversation",
    ),
    (
        "GET",
        "/{conversation_id}/messages",
        None,
        "list_messages",
    ),
    (
        "POST",
        "/{conversation_id}/messages/search",
        {"query": "deployment"},
        "search_messages",
    ),
]


@pytest.mark.parametrize(
    ("method", "suffix", "payload", "_operation"),
    READ_OPERATIONS,
)
def test_conversation_reads_require_authentication(
    method: str,
    suffix: str,
    payload: dict[str, str] | None,
    _operation: str,
) -> None:
    """Reject unauthenticated conversation retrieval requests."""

    application = create_app()

    base_path = f"{API_PREFIX}/projects/{uuid4()}/ai/conversations"

    path = base_path + suffix.format(
        conversation_id=uuid4(),
    )

    with TestClient(application) as client:
        response = client.request(
            method,
            path,
            json=payload,
        )

    assert response.status_code == 401


@pytest.mark.parametrize(
    ("method", "suffix", "payload", "operation"),
    READ_OPERATIONS,
)
def test_inaccessible_conversation_reads(
    conversation_api: tuple[TestClient, Mock, Mock, Mock],
    method: str,
    suffix: str,
    payload: dict[str, str] | None,
    operation: str,
) -> None:
    """Reject inaccessible conversation records."""

    client, service, store, _ = conversation_api

    repository_method = getattr(
        store,
        operation,
    )

    repository_method.side_effect = NotFoundError()

    base_path = f"{API_PREFIX}/projects/{uuid4()}/ai/conversations"

    path = base_path + suffix.format(
        conversation_id=uuid4(),
    )

    response = client.request(
        method,
        path,
        json=payload,
    )

    assert response.status_code == 404

    repository_method.assert_awaited_once()

    service.analyze_conversation.assert_not_awaited()


@pytest.mark.parametrize(
    ("method", "suffix", "payload", "operation"),
    [
        (
            "GET",
            "?offset=-1",
            None,
            "list_conversations",
        ),
        (
            "GET",
            f"?offset={AI_CONVERSATION_MAX_OFFSET + 1}",
            None,
            "list_conversations",
        ),
        (
            "GET",
            "?limit=0",
            None,
            "list_conversations",
        ),
        (
            "GET",
            f"?limit={PAGE_SIZE + 1}",
            None,
            "list_conversations",
        ),
        (
            "GET",
            (
                "/{conversation_id}/messages?after_sequence="
                f"{AI_CONVERSATION_MAX_MESSAGES + 1}"
            ),
            None,
            "list_messages",
        ),
        (
            "POST",
            "/{conversation_id}/messages/search",
            {"query": "   "},
            "search_messages",
        ),
        (
            "POST",
            "/{conversation_id}/messages/search",
            {
                "query": "x" * (AI_CONVERSATION_SEARCH_MAX_LENGTH + 1),
            },
            "search_messages",
        ),
        (
            "POST",
            "/{conversation_id}/messages/search",
            {
                "query": "deployment",
                "owner_id": "unauthorised-owner",
            },
            "search_messages",
        ),
    ],
)
def test_invalid_conversation_read_parameters(
    conversation_api: tuple[TestClient, Mock, Mock, Mock],
    method: str,
    suffix: str,
    payload: dict[str, str] | None,
    operation: str,
) -> None:
    """Reject invalid input before querying the repository."""

    client, service, store, _ = conversation_api

    base_path = f"{API_PREFIX}/projects/{uuid4()}/ai/conversations"

    path = base_path + suffix.format(
        conversation_id=uuid4(),
    )

    response = client.request(
        method,
        path,
        json=payload,
    )

    assert response.status_code == 422

    repository_method = getattr(
        store,
        operation,
    )

    repository_method.assert_not_awaited()

    service.analyze_conversation.assert_not_awaited()


def test_rename_conversation(
    conversation_api: tuple[TestClient, Mock, Mock, Mock],
) -> None:
    """Rename a conversation using the authenticated principal."""

    client, service, store, principal = conversation_api

    project_id = uuid4()
    conversation_id = uuid4()

    path = f"{API_PREFIX}/projects/{project_id}/ai/conversations/{conversation_id}"

    response = client.patch(
        path,
        json={
            "title": "   December Risk Analysis   ",
        },
    )

    assert response.status_code == 200

    assert response.json() == {
        "success": True,
        "message": "Conversation renamed successfully.",
        "data": None,
    }

    assert response.headers["Cache-Control"] == "no-store"

    store.rename_conversation.assert_awaited_once_with(
        actor=principal,
        project_id=project_id,
        conversation_id=conversation_id,
        payload=ConversationRename(
            title="December Risk Analysis",
        ),
    )

    service.analyze_conversation.assert_not_awaited()


def test_delete_conversation(
    conversation_api: tuple[TestClient, Mock, Mock, Mock],
) -> None:
    """Delete an owned conversation without returning its content."""

    client, service, store, principal = conversation_api

    project_id = uuid4()
    conversation_id = uuid4()

    path = f"{API_PREFIX}/projects/{project_id}/ai/conversations/{conversation_id}"

    response = client.delete(path)

    assert response.status_code == 204

    assert response.content == b""

    assert response.headers["Cache-Control"] == "no-store"

    store.delete_conversation.assert_awaited_once_with(
        actor=principal,
        project_id=project_id,
        conversation_id=conversation_id,
    )

    service.analyze_conversation.assert_not_awaited()


@pytest.mark.parametrize(
    "payload",
    [
        {"title": ""},
        {"title": "   "},
        {"title": "x" * (TITLE_MAX_LENGTH + 1)},
        {"title": 12345},
        {},
        {
            "title": "Project Analysis",
            "owner_id": "unauthorised-owner",
        },
    ],
)
def test_invalid_conversation_rename(
    conversation_api: tuple[TestClient, Mock, Mock, Mock],
    payload: dict[str, object],
) -> None:
    """Reject invalid titles and unexpected ownership fields."""

    client, service, store, _ = conversation_api

    project_id = uuid4()
    conversation_id = uuid4()

    path = f"{API_PREFIX}/projects/{project_id}/ai/conversations/{conversation_id}"

    response = client.patch(
        path,
        json=payload,
    )

    assert response.status_code == 422

    store.rename_conversation.assert_not_awaited()

    service.analyze_conversation.assert_not_awaited()


@pytest.mark.parametrize(
    ("method", "payload"),
    [
        ("PATCH", {"title": "Updated title"}),
        ("DELETE", None),
    ],
)
def test_conversation_mutations_require_authentication(
    method: str,
    payload: dict[str, str] | None,
) -> None:
    """Reject unauthenticated rename and delete requests."""

    application = create_app()

    project_id = uuid4()
    conversation_id = uuid4()

    path = f"{API_PREFIX}/projects/{project_id}/ai/conversations/{conversation_id}"

    with TestClient(application) as client:
        response = client.request(
            method,
            path,
            json=payload,
        )

    assert response.status_code == 401


@pytest.mark.parametrize(
    ("method", "payload", "operation"),
    [
        (
            "PATCH",
            {"title": "Updated title"},
            "rename_conversation",
        ),
        (
            "DELETE",
            None,
            "delete_conversation",
        ),
    ],
)
def test_inaccessible_conversation_mutations(
    conversation_api: tuple[TestClient, Mock, Mock, Mock],
    method: str,
    payload: dict[str, str] | None,
    operation: str,
) -> None:
    """Do not expose inaccessible or nonexistent conversations."""

    client, service, store, _ = conversation_api

    project_id = uuid4()
    conversation_id = uuid4()

    repository_method = getattr(store, operation)

    repository_method.side_effect = NotFoundError()

    path = f"{API_PREFIX}/projects/{project_id}/ai/conversations/{conversation_id}"

    response = client.request(
        method,
        path,
        json=payload,
    )

    assert response.status_code == 404

    repository_method.assert_awaited_once()

    service.analyze_conversation.assert_not_awaited()


def test_rename_conversation_permission_revoked(
    conversation_api: tuple[TestClient, Mock, Mock, Mock],
) -> None:
    """Reject renaming when required permissions are revoked."""

    client, service, store, _ = conversation_api

    project_id = uuid4()
    conversation_id = uuid4()

    store.rename_conversation.side_effect = ForbiddenError()

    path = f"{API_PREFIX}/projects/{project_id}/ai/conversations/{conversation_id}"

    response = client.patch(
        path,
        json={
            "title": "Updated project analysis",
        },
    )

    assert response.status_code == 403

    store.rename_conversation.assert_awaited_once()

    service.analyze_conversation.assert_not_awaited()


@pytest.mark.parametrize(
    ("error_class", "expected_status"),
    [
        (AIConversationConflictError, 409),
        (AIResponseValidationError, 502),
        (AIInvalidEvidenceError, 502),
        (AIConfigurationError, 503),
        (AIExecutionError, 503),
        (AIDisabledError, 503),
    ],
)
def test_ai_generation_error_response(
    conversation_api: tuple[TestClient, Mock, Mock, Mock],
    error_class: type[AppError],
    expected_status: int,
) -> None:
    """Return safe, non-cacheable AI error responses."""

    client, service, _, _ = conversation_api

    project_id = uuid4()

    error = error_class()

    service.analyze_conversation.side_effect = error

    response = client.post(
        f"{API_PREFIX}/projects/{project_id}/ai/conversations",
        json={
            "question": "Analyze the current project.",
        },
    )

    assert response.status_code == expected_status

    assert response.json() == {
        "success": False,
        "error": {
            "code": error.code,
            "message": error.message,
        },
    }

    assert response.headers[HTTP_CACHE_CONTROL_HEADER] == (HTTP_CACHE_CONTROL_NO_STORE)

    assert "data" not in response.json()

    service.analyze_conversation.assert_awaited_once()
