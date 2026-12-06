from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    create_async_engine,
)

from app.db.config import DatabaseSettings


def build_database_engine(
    settings: DatabaseSettings,
) -> AsyncEngine:
    """Create a configured asynchronous PostgreSQL engine."""

    return create_async_engine(
        url=settings.database_url,
        echo=False,
        hide_parameters=True,
        pool_size=settings.pool_size,
        max_overflow=settings.max_overflow,
        pool_timeout=settings.pool_timeout,
        pool_recycle=settings.pool_recycle,
        pool_pre_ping=True,
        connect_args={
            "connect_timeout": settings.connect_timeout,
        },
    )
