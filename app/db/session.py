from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
)

from app.core.exceptions import ServiceUnavailableError


def build_session_factory(
    engine: AsyncEngine,
) -> async_sessionmaker[AsyncSession]:
    """Create a reusable asynchronous database session factory."""

    return async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        autoflush=False,
        expire_on_commit=False,
    )


def get_database_session_factory(
    request: Request,
) -> async_sessionmaker[AsyncSession]:
    """Retrieve the application's configured database session factory."""

    session_factory: async_sessionmaker[AsyncSession] | None = getattr(
        request.app.state,
        "db_session_factory",
        None,
    )

    if session_factory is None:
        raise ServiceUnavailableError()

    return session_factory


async def get_database_session(
    request: Request,
) -> AsyncIterator[AsyncSession]:
    """Provide an independent database session for an API request."""

    session_factory = get_database_session_factory(request)

    async with session_factory() as session:
        yield session


DatabaseSessionFactory = Annotated[
    async_sessionmaker[AsyncSession],
    Depends(get_database_session_factory),
]


DatabaseSession = Annotated[
    AsyncSession,
    Depends(get_database_session, scope="function"),
]
