import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.core.exceptions import (
    AppError,
    BadRequestError,
    ForbiddenError,
    ServiceUnavailableError,
    UnauthorizedError,
)


@pytest.mark.parametrize("status_code", [399, 600])
def test_app_error_rejects_invalid_status(
    status_code: int,
) -> None:
    """Application errors must use valid HTTP error codes."""

    with pytest.raises(
        ValueError,
        match=r"(?i)status|400|599",
    ):
        AppError(
            code="INVALID_ERROR",
            message="Invalid application error.",
            status_code=status_code,
        )


@pytest.mark.parametrize(
    "error_class,expected_status,expected_code",
    [
        (BadRequestError, 400, "BAD_REQUEST"),
        (UnauthorizedError, 401, "UNAUTHORIZED"),
        (ForbiddenError, 403, "FORBIDDEN"),
        (
            ServiceUnavailableError,
            503,
            "SERVICE_UNAVAILABLE",
        ),
    ],
)
def test_application_error_defaults(
    error_class: type[AppError],
    expected_status: int,
    expected_code: str,
) -> None:
    """Application exceptions should have correct default metadata."""

    error = error_class()

    assert isinstance(error, AppError)
    assert error.status_code == expected_status
    assert error.code == expected_code
    assert error.message
    assert str(error) == error.message


@pytest.fixture
def boundary_application(
    api_app: FastAPI,
) -> FastAPI:
    """Create an application for error boundary testing."""

    @api_app.get("/test/http-error/{status_code}")
    async def raise_http_error(
        status_code: int,
    ) -> None:
        raise HTTPException(
            status_code=status_code,
            detail="Private diagnostic information",
        )

    @api_app.get("/test/service-unavailable")
    async def service_unavailable() -> None:
        raise ServiceUnavailableError()

    return api_app


@pytest.mark.parametrize("status_code", [204, 205, 304])
def test_http_status_without_response_body(
    boundary_application: FastAPI,
    status_code: int,
) -> None:
    """Statuses that prohibit content must have an empty body."""

    with TestClient(boundary_application) as client:
        response = client.get(f"/test/http-error/{status_code}")

    assert response.status_code == status_code
    assert response.content == b""
    assert "X-Request-ID" in response.headers


@pytest.mark.parametrize(
    "status_code,expected_code,expected_message",
    [
        (
            499,
            "HTTP_ERROR",
            "The request could not be processed.",
        ),
        (
            503,
            "SERVICE_UNAVAILABLE",
            "An internal or upstream service error occurred.",
        ),
    ],
)
def test_http_error_fallback_response(
    boundary_application: FastAPI,
    status_code: int,
    expected_code: str,
    expected_message: str,
) -> None:
    """Unusual HTTP errors should return safe responses."""

    with TestClient(boundary_application) as client:
        response = client.get(f"/test/http-error/{status_code}")

    assert response.status_code == status_code

    assert response.json() == {
        "success": False,
        "error": {
            "code": expected_code,
            "message": expected_message,
        },
    }

    assert "Private diagnostic information" not in response.text
    assert "X-Request-ID" in response.headers


def test_service_unavailable_application_error(
    boundary_application: FastAPI,
) -> None:
    """Known service failures should return standard HTTP 503 errors."""

    with TestClient(boundary_application) as client:
        response = client.get("/test/service-unavailable")

    assert response.status_code == 503
    assert response.json()["success"] is False

    assert response.json()["error"]["code"] == "SERVICE_UNAVAILABLE"

    assert "X-Request-ID" in response.headers
