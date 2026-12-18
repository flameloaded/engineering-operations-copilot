from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audit.models import AuditLog
from app.modules.audit.repository import AuditLogRepository


async def record(
    session: AsyncSession,
    actor: UUID | None,
    action: str,
    resource_id: UUID | None = None,
) -> None:
    await AuditLogRepository(session).create(
        AuditLog(actor_id=actor, action=action, resource_id=resource_id)
    )
