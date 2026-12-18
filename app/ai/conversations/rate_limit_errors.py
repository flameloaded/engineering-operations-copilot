from fastapi import HTTPException, status

from app.shared.constants import AI_GENERATION_BUSY_RETRY_SECONDS


def generation_limit_error(
    message: str,
    retry_after: int,
) -> HTTPException:
    """Construct a standard AI rate-limit response."""

    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail=message,
        headers={
            "Retry-After": str(retry_after),
        },
    )


def generation_busy_error() -> HTTPException:
    """Reject overlapping AI generation requests."""

    return generation_limit_error(
        "An AI request is already in progress.",
        AI_GENERATION_BUSY_RETRY_SECONDS,
    )


def generation_quota_error(
    retry_after: int,
) -> HTTPException:
    """Reject AI generation requests beyond the rolling quota."""

    return generation_limit_error(
        "AI generation rate limit exceeded.",
        retry_after,
    )
