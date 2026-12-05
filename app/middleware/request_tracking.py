import logging
from time import perf_counter
from uuid import uuid4

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.logging import get_logger
from app.core.request_context import request_id_context

logger = get_logger("middleware.requests")

REQUEST_ID_HEADER = "X-Request-ID"


class RequestTrackingMiddleware:
    """Track HTTP requests and correlate application log records."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = str(uuid4())
        started_at = perf_counter()

        state = scope.setdefault("state", {})
        state["request_id"] = request_id

        token = request_id_context.set(request_id)

        status_code: int | None = None

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code

            if message["type"] == "http.response.start":
                status_code = message["status"]

                headers = MutableHeaders(scope=message)
                headers[REQUEST_ID_HEADER] = request_id

            await send(message)

        try:
            await self.app(
                scope,
                receive,
                send_wrapper,
            )

        except Exception as exc:
            self._log_request(
                scope=scope,
                started_at=started_at,
                status_code=(status_code if status_code is not None else 500),
                event="request_failed",
                error_type=type(exc).__name__,
            )

            raise

        else:
            self._log_request(
                scope=scope,
                started_at=started_at,
                status_code=status_code,
                event="request_completed",
            )

        finally:
            request_id_context.reset(token)

    @staticmethod
    def _log_request(
        *,
        scope: Scope,
        started_at: float,
        status_code: int | None,
        event: str,
        error_type: str | None = None,
    ) -> None:
        """Record request metadata without logging sensitive input."""

        duration_ms = round(
            (perf_counter() - started_at) * 1000,
            2,
        )

        route = scope.get("route")
        route_path = getattr(route, "path", None) or "<unmatched>"

        level = logging.INFO

        if error_type is not None or (status_code is not None and status_code >= 500):
            level = logging.ERROR

        elif status_code is not None and status_code >= 400:
            level = logging.WARNING

        logger.log(
            level,
            event,
            extra={
                "method": scope["method"],
                "path": route_path,
                "status_code": status_code,
                "duration_ms": duration_ms,
                "error_type": error_type,
            },
        )
