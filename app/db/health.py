import asyncio

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine


async def check_database_connection(
    engine: AsyncEngine,
    *,
    timeout_seconds: float = 3.0,
) -> bool:
    """Check whether PostgreSQL can execute a simple query."""

    try:
        async with asyncio.timeout(timeout_seconds):
            async with engine.connect() as connection:
                result = await connection.execute(text("SELECT 1"))

                return bool(result.scalar_one() == 1)

    except (SQLAlchemyError, TimeoutError):
        return False
