from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError
from app.db.session import DatabaseSession


async def unit_of_work(session: DatabaseSession) -> AsyncIterator[AsyncSession]:
    """One service transaction per API operation, shared with auth dependencies."""
    try:
        async with session.begin():
            yield session
    except IntegrityError:
        raise ConflictError(
            "The operation conflicts with existing records or constraints."
        ) from None


WorkSession = Annotated[AsyncSession, Depends(unit_of_work, scope="function")]
