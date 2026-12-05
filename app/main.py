from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routes.health import router as health_router
from app.core.config import Settings, get_settings
from app.core.error_handlers import register_exception_handlers
from app.core.logging import configure_logging
from app.middleware.request_tracking import RequestTrackingMiddleware


@asynccontextmanager
async def lifespan(
    application: FastAPI,
) -> AsyncIterator[None]:
    """Manage application startup and shutdown."""

    settings = application.state.settings

    logger = configure_logging(settings)

    logger.info("application_started")

    try:
        yield
    finally:
        logger.info("application_stopped")


def create_app(
    settings: Settings | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application."""

    config = settings if settings is not None else get_settings()

    application = FastAPI(
        title=config.app_name,
        description=(
            "An AI-powered platform for engineering intelligence, "
            "task management, technical documentation, risk detection "
            "and automated reporting."
        ),
        version="0.1.0",
        debug=config.debug,
        lifespan=lifespan,
    )

    application.state.settings = config

    application.add_middleware(RequestTrackingMiddleware)

    register_exception_handlers(application)

    application.include_router(health_router)

    return application


app = create_app()
