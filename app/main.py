from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine

from app.ai.conversations.router import router as conversation_router
from app.ai.usage_router import router as ai_usage_router
from app.api.routes.health import router as health_router
from app.api.routes.readiness import router as readiness_router
from app.core.config import Settings, get_settings
from app.core.error_handlers import register_exception_handlers
from app.core.logging import configure_logging
from app.db.config import DatabaseSettings
from app.db.engine import build_database_engine
from app.db.session import build_session_factory
from app.middleware.request_tracking import RequestTrackingMiddleware
from app.modules.audit.router import router as audit_router
from app.modules.auth.router import router as auth_router
from app.modules.github.router import router as github_router
from app.modules.intelligence.router import router as intelligence_router
from app.modules.permissions.router import router as permissions_router
from app.modules.projects.router import router as projects_router
from app.modules.roles.router import router as roles_router
from app.modules.tasks.router import router as tasks_router
from app.modules.teams.router import router as teams_router
from app.modules.users.router import router as users_router
from app.shared.constants import API_PREFIX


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

    application.include_router(
        auth_router,
        prefix=API_PREFIX,
    )

    application.include_router(
        users_router,
        prefix=API_PREFIX,
    )

    application.include_router(
        teams_router,
        prefix=API_PREFIX,
    )

    application.include_router(
        roles_router,
        prefix=API_PREFIX,
    )

    application.include_router(
        permissions_router,
        prefix=API_PREFIX,
    )

    application.include_router(
        audit_router,
        prefix=API_PREFIX,
    )

    application.include_router(
        projects_router,
        prefix=API_PREFIX,
    )

    application.include_router(
        tasks_router,
        prefix=API_PREFIX,
    )

    application.include_router(
        github_router,
        prefix=API_PREFIX,
    )

    application.include_router(
        intelligence_router,
        prefix=API_PREFIX,
    )

    # Register the persistent AI conversation endpoints.
    application.include_router(
        conversation_router,
        prefix=API_PREFIX,
    )
    application.include_router(
        ai_usage_router,
        prefix=API_PREFIX,
    )

    return application


app = create_app(enable_database=True)
