import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.exceptions import ConflictError, NotFoundError
from app.main import create_app


@pytest.fixture
def test_application(
    api_app: FastAPI,
) -> FastAPI:
    """Create an isolated application for exception testing."""

    settings = Settings(
        _env_file=None,
        app_env="testing",
        debug=False,
        log_level="INFO",
    )

    application = create_app(settings)

    @application.get("/test/not-found")
    async def raise_not_found() -> None:
        raise NotFoundError(
            code="REPOSITORY_NOT_FOUND",
            message="The requested repository could not be found.",
        )

    @application.get("/test/conflict")
    async def raise_conflict() -> None:
        raise ConflictError(
            code="REPOSITORY_ALREADY_CONNECTED",
            message="This repository has already been connected.",
        )

    @application.get("/test/validation/{item_id}")
    async def validate_item(item_id: int) -> dict[str, int]:
        return {"item_id": item_id}

    @application.get("/test/unauthorized")
    async def raise_unauthorized() -> None:
        raise HTTPException(
            status_code=401,
            detail="Authentication required",
            headers={
                "WWW-Authenticate": "Bearer",
            },
        )

    @application.get("/test/unexpected")
    async def raise_unexpected_error() -> None:
        raise RuntimeError("Sensitive internal application information")

    return application


def test_application_not_found_error(
    test_application: FastAPI,
) -> None:
    """Custom not-found exceptions should return HTTP 404."""

    with TestClient(test_application) as client:
        response = client.get("/test/not-found")

    assert response.status_code == 404

    assert response.json() == {
        "success": False,
        "error": {
            "code": "REPOSITORY_NOT_FOUND",
            "message": "The requested repository could not be found.",
        },
    }


def test_application_conflict_error(
    test_application: FastAPI,
) -> None:
    """Business conflicts should return HTTP 409."""

    with TestClient(test_application) as client:
        response = client.get("/test/conflict")

    assert response.status_code == 409

    assert response.json()["error"]["code"] == ("REPOSITORY_ALREADY_CONNECTED")


def test_unknown_route_returns_standard_error(
    test_application: FastAPI,
) -> None:
    """Unknown routes should use the standard error format."""

    with TestClient(test_application) as client:
        response = client.get("/unknown-endpoint")

    assert response.status_code == 404
    assert response.json()["success"] is False
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_invalid_request_returns_validation_error(
    test_application: FastAPI,
) -> None:
    """Invalid request parameters should return HTTP 422."""

    with TestClient(test_application) as client:
        response = client.get("/test/validation/not-an-integer")

    assert response.status_code == 422
    assert response.json()["success"] is False
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_http_exception_preserves_authentication_headers(
    test_application: FastAPI,
) -> None:
    """HTTP exception handlers must preserve required headers."""

    with TestClient(test_application) as client:
        response = client.get("/test/unauthorized")

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


def test_unexpected_error_returns_safe_response(
    test_application: FastAPI,
) -> None:
    """Unexpected errors must not expose internal information."""

    with TestClient(
        test_application,
        raise_server_exceptions=False,
    ) as client:
        response = client.get("/test/unexpected")

    assert response.status_code == 500

    assert response.json() == {
        "success": False,
        "error": {
            "code": "INTERNAL_SERVER_ERROR",
            "message": ("An unexpected error occurred. Please try again later."),
        },
    }

    assert "Sensitive internal" not in response.text
