from typing import Literal

from fastapi import APIRouter, status
from pydantic import BaseModel

from app.schemas.responses import ErrorResponse

router = APIRouter(tags=["Health"])


class HealthResponse(BaseModel):
    """Application health response."""

    status: Literal["ok"]
    service: str


@router.get(
    "/health",
    response_model=HealthResponse,
    status_code=status.HTTP_200_OK,
    summary="Application health check",
    responses={
        500: {
            "model": ErrorResponse,
            "description": "Internal server error",
        },
    },
)
async def health_check() -> HealthResponse:
    """Confirm that the application is running."""

    return HealthResponse(
        status="ok",
        service="engineering-operations-copilot",
    )
