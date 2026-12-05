import asyncio
import json
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.types import Message, Receive, Scope, Send

from app.core.exceptions import NotFoundError
from app.core.logging import get_logger
from app.core.request_context import (
    get_request_id,
    request_id_context,
)
from app.middleware.request_tracking import RequestTrackingMiddleware


@pytest.fixture
def application(
    api_app: FastAPI,
) -> FastAPI:
    """Create an application for request tracking tests."""

    @api_app.get("/test/items/{item_id}")
    async def get_item(
        item_id: int,
    ) -> dict[str, int]:
        get_logger("test").info("item_retrieved")

        return {"item_id": item_id}

    @api_app.get("/test/failure")
    async def unexpected_failure() -> None:
        raise RuntimeError("Sensitive internal information")

    @api_app.get("/test/not-found")
    async def resource_not_found() -> None:
        raise NotFoundError(
            code="ITEM_NOT_FOUND",
            message="The requested item could not be found.",
        )

    return api_app


def parse_logs(output: str) -> list[dict]:
    """Extract structured JSON records from captured output."""

    return [json.loads(line) for line in output.splitlines() if line.startswith("{")]


def test_requests_receive_unique_ids(
    application: FastAPI,
) -> None:
    """Every request should receive a unique UUID."""

    with TestClient(application) as client:
        first = client.get("/health")
        second = client.get("/health")

    first_id = first.headers["X-Request-ID"]
    second_id = second.headers["X-Request-ID"]

    assert UUID(first_id).version == 4
    assert UUID(second_id).version == 4
    assert first_id != second_id


def test_client_request_id_is_not_trusted(
    application: FastAPI,
) -> None:
    """External clients should not control internal request IDs."""

    with TestClient(application) as client:
        response = client.get(
            "/health",
            headers={"X-Request-ID": "untrusted-client-id"},
        )

    request_id = response.headers["X-Request-ID"]

    assert request_id != "untrusted-client-id"
    assert UUID(request_id).version == 4


def test_not_found_response_contains_request_id(
    application: FastAPI,
) -> None:
    """HTTP 404 responses should contain a request identifier."""

    with TestClient(application) as client:
        response = client.get("/nonexistent")

    assert response.status_code == 404
    assert UUID(response.headers["X-Request-ID"]).version == 4
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_validation_error_contains_request_id(
    application: FastAPI,
) -> None:
    """HTTP 422 responses should contain a request identifier."""

    with TestClient(application) as client:
        response = client.get("/test/items/invalid")

    assert response.status_code == 422
    assert UUID(response.headers["X-Request-ID"]).version == 4


def test_unexpected_error_preserves_request_id(
    application: FastAPI,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Unexpected errors should remain traceable and safe."""

    with TestClient(
        application,
        raise_server_exceptions=False,
    ) as client:
        response = client.get("/test/failure")

    request_id = response.headers["X-Request-ID"]
    records = parse_logs(capsys.readouterr().err)

    assert response.status_code == 500
    assert UUID(request_id).version == 4

    assert "Sensitive internal information" not in response.text

    failures = [record for record in records if record["event"] == "request_failed"]

    errors = [record for record in records if record["event"] == "unhandled_exception"]

    assert len(failures) == 1
    assert len(errors) == 1

    assert failures[0]["request_id"] == request_id
    assert errors[0]["request_id"] == request_id


def test_request_logs_contain_safe_metadata(
    application: FastAPI,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Request logs should contain approved contextual fields."""

    with TestClient(application) as client:
        response = client.get("/test/items/12345?token=private-test-value")

    output = capsys.readouterr().err
    records = parse_logs(output)

    request_log = next(
        record for record in records if record["event"] == "request_completed"
    )

    service_log = next(
        record for record in records if record["event"] == "item_retrieved"
    )

    assert request_log["method"] == "GET"
    assert request_log["path"] == "/test/items/{item_id}"
    assert request_log["status_code"] == 200
    assert request_log["duration_ms"] >= 0

    assert request_log["request_id"] == response.headers["X-Request-ID"]

    assert service_log["request_id"] == request_log["request_id"]

    assert "private-test-value" not in output


def test_business_error_logs_are_correlated(
    application: FastAPI,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Business errors should share the request identifier."""

    with TestClient(application) as client:
        response = client.get("/test/not-found")

    records = parse_logs(capsys.readouterr().err)

    error_log = next(
        record for record in records if record["event"].startswith("application_error")
    )

    assert response.status_code == 404

    assert error_log["request_id"] == response.headers["X-Request-ID"]


def test_request_context_is_restored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Middleware should restore the previous request context."""

    observed_ids: list[str | None] = []

    async def downstream(
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:
        observed_ids.append(get_request_id())

        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [],
            }
        )

        await send(
            {
                "type": "http.response.body",
                "body": b"",
            }
        )

    async def receive() -> Message:
        return {
            "type": "http.request",
            "body": b"",
        }

    async def send(_message: Message) -> None:
        pass

    monkeypatch.setattr(
        RequestTrackingMiddleware,
        "_log_request",
        staticmethod(lambda **kwargs: None),
    )

    middleware = RequestTrackingMiddleware(downstream)

    async def run_request() -> None:
        token = request_id_context.set("previous-context")

        try:
            await middleware(
                {
                    "type": "http",
                    "method": "GET",
                },
                receive,
                send,
            )

            assert get_request_id() == "previous-context"

        finally:
            request_id_context.reset(token)

    asyncio.run(run_request())

    assert observed_ids[0] is not None
    assert observed_ids[0] != "previous-context"
