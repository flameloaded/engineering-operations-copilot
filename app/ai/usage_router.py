from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.ai.usage import AIUsageService, AIUsageSummary
from app.db.unit_of_work import WorkSession
from app.modules.auth.dependencies import CurrentIdentity
from app.schemas.responses import SuccessResponse
from app.shared.constants import (
    AI_USAGE_REPORT_DEFAULT_DAYS,
    AI_USAGE_REPORT_MAX_DAYS,
    HTTP_CACHE_CONTROL_HEADER,
    HTTP_CACHE_CONTROL_NO_STORE,
)

router = APIRouter(
    prefix="/ai/usage",
    tags=["AI Usage"],
)


@router.get("")
async def get_ai_usage(
    response: Response,
    identity: CurrentIdentity,
    session: WorkSession,
    days: Annotated[
        int,
        Query(
            ge=1,
            le=AI_USAGE_REPORT_MAX_DAYS,
        ),
    ] = AI_USAGE_REPORT_DEFAULT_DAYS,
) -> SuccessResponse[AIUsageSummary]:
    """Retrieve administrator-only recorded AI usage."""

    summary = await AIUsageService(session).summary(
        actor=identity.principal,
        days=days,
    )

    response.headers[HTTP_CACHE_CONTROL_HEADER] = HTTP_CACHE_CONTROL_NO_STORE

    return SuccessResponse[AIUsageSummary].create(
        summary,
        message="AI usage retrieved successfully.",
    )
