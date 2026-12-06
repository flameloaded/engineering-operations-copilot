from typing import Literal

from fastapi import APIRouter, Request, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.exceptions import ServiceUnavailableError
from app.db.health import check_database_connection
from app.schemas.responses import ErrorResponse

router = APIRouter(
    tags=["Health"],
)


class ReadinessResponse(BaseModel):
    """Successful application readiness response."""

    status: Literal["ready"] = "ready"
    database: Literal["available"] = "available"


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    responses={
        503: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
    status_code=status.HTTP_200_OK,
)
async def readiness_check(
    request: Request,
) -> ReadinessResponse:
    """Verify that required database infrastructure is available."""

    engine: AsyncEngine | None = request.app.state.db_engine

    if engine is None:
        raise ServiceUnavailableError()

    database_available = await check_database_connection(
        engine,
    )

    if not database_available:
        raise ServiceUnavailableError()

    return ReadinessResponse()
