from collections.abc import Mapping
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.exceptions import AppError
from app.core.logging import get_logger
from app.schemas.responses import ErrorDetail, ErrorResponse
from app.shared.constants import (
    HTTP_CACHE_CONTROL_HEADER,
    HTTP_CACHE_CONTROL_NO_STORE,
)

logger = get_logger("errors")


HTTP_ERROR_CODES: dict[int, str] = {
    400: "BAD_REQUEST",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    422: "VALIDATION_ERROR",
    429: "RATE_LIMIT_EXCEEDED",
    500: "INTERNAL_SERVER_ERROR",
    502: "BAD_GATEWAY",
    503: "SERVICE_UNAVAILABLE",
    504: "GATEWAY_TIMEOUT",
}


def build_error_response(
    *,
    status_code: int,
    code: str,
    message: str,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    """Construct a consistent, non-cacheable API error response."""

    payload = ErrorResponse(
        error=ErrorDetail(
            code=code,
            message=message,
        ),
    )

    response = JSONResponse(
        status_code=status_code,
        content=payload.model_dump(mode="json"),
        headers=headers,
    )

    response.headers[HTTP_CACHE_CONTROL_HEADER] = HTTP_CACHE_CONTROL_NO_STORE

    return response


async def app_error_handler(
    _request: Request,
    exc: Exception,
) -> JSONResponse:
    """Handle known application-level exceptions."""

    if not isinstance(exc, AppError):
        raise exc

    if exc.status_code >= 500:
        logger.error(
            "application_error code=%s status=%s",
            exc.code,
            exc.status_code,
        )
    else:
        logger.warning(
            "application_error code=%s status=%s",
            exc.code,
            exc.status_code,
        )

    return build_error_response(
        status_code=exc.status_code,
        code=exc.code,
        message=exc.message,
    )


async def http_error_handler(
    _request: Request,
    exc: Exception,
) -> Response:
    """Handle framework-generated HTTP exceptions."""

    if not isinstance(exc, StarletteHTTPException):
        raise exc

    status_code = exc.status_code

    if status_code < 200 or status_code in (204, 205, 304):
        return Response(
            status_code=status_code,
            headers=exc.headers,
        )

    code = HTTP_ERROR_CODES.get(
        status_code,
        "HTTP_ERROR",
    )

    if status_code >= 500:
        message = "An internal or upstream service error occurred."
    else:
        try:
            message = HTTPStatus(status_code).phrase
        except ValueError:
            message = "The request could not be processed."

    return build_error_response(
        status_code=status_code,
        code=code,
        message=message,
        headers=exc.headers,
    )


async def validation_error_handler(
    _request: Request,
    _exc: Exception,
) -> JSONResponse:
    """Handle invalid request parameters and payloads."""

    return build_error_response(
        status_code=422,
        code="VALIDATION_ERROR",
        message="One or more request fields are invalid.",
    )


async def unexpected_error_handler(
    request: Request,
    exc: Exception,
) -> JSONResponse:
    """Handle unexpected application failures."""

    request_id = getattr(
        request.state,
        "request_id",
        None,
    )

    logger.error(
        "unhandled_exception",
        extra={
            "request_id": request_id,
            "error_type": type(exc).__name__,
            "status_code": 500,
        },
    )

    headers = {"X-Request-ID": request_id} if request_id is not None else None

    return build_error_response(
        status_code=500,
        code="INTERNAL_SERVER_ERROR",
        message="An unexpected error occurred. Please try again later.",
        headers=headers,
    )


def register_exception_handlers(
    application: FastAPI,
) -> None:
    """Register the application's centralised error handlers."""

    application.add_exception_handler(
        AppError,
        app_error_handler,
    )

    application.add_exception_handler(
        StarletteHTTPException,
        http_error_handler,
    )

    application.add_exception_handler(
        RequestValidationError,
        validation_error_handler,
    )

    application.add_exception_handler(
        Exception,
        unexpected_error_handler,
    )
