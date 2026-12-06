from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine

from app.api.routes.health import router as health_router
from app.api.routes.readiness import router as readiness_router
from app.core.config import Settings, get_settings
from app.core.error_handlers import register_exception_handlers
from app.core.logging import configure_logging
from app.db.config import DatabaseSettings
from app.db.engine import build_database_engine
from app.db.session import build_session_factory
from app.middleware.request_tracking import RequestTrackingMiddleware


@asynccontextmanager
async def lifespan(
    application: FastAPI,
) -> AsyncIterator[None]:
    """Manage application resources during startup and shutdown."""

    settings = application.state.settings

    logger = configure_logging(settings)

    engine: AsyncEngine | None = None

    try:
        if application.state.database_enabled:
            database_settings: DatabaseSettings = (
                application.state.database_settings or DatabaseSettings()
            )

            engine = build_database_engine(
                database_settings,
            )

            application.state.db_engine = engine

            logger.info("database_engine_initialized")

            application.state.db_session_factory = build_session_factory(engine)

            logger.info("database_session_factory_initialized")

        logger.info("application_started")

        yield

    finally:
        application.state.db_session_factory = None

        try:
            if engine is not None:
                await engine.dispose()

                logger.info("database_engine_disposed")

        finally:
            application.state.db_engine = None

            logger.info("application_stopped")


def create_app(
    settings: Settings | None = None,
    *,
    enable_database: bool = False,
    database_settings: DatabaseSettings | None = None,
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

    application.state.database_enabled = (
        enable_database or database_settings is not None
    )

    application.state.database_settings = database_settings

    application.state.db_engine = None

    application.state.db_session_factory = None

    application.add_middleware(
        RequestTrackingMiddleware,
    )

    register_exception_handlers(application)

    application.include_router(health_router)
    application.include_router(readiness_router)

    return application


app = create_app(enable_database=True)
