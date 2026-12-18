import json
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.intelligence.service import IntelligenceService
from app.modules.permissions.policy import Principal
from app.shared.constants import (
    AI_PROJECT_SNAPSHOT_EVIDENCE_PREFIX,
)


@dataclass(frozen=True, slots=True)
class EngineeringContext:
    """Carry serialized authorized data and its valid evidence identifiers."""

    context: str
    evidence_ids: frozenset[str]


class EngineeringDataTools:
    """Provide read-only data for one server-selected project."""

    def __init__(
        self,
        session: AsyncSession,
        actor: Principal,
        project_id: UUID,
    ) -> None:
        self._intelligence = IntelligenceService(session)
        self._actor = actor
        self._project_id = project_id

    async def get_project_context(self) -> EngineeringContext:
        """Retrieve and serialize an authorized project snapshot."""

        snapshot = await self._intelligence.snapshot(
            self._actor,
            self._project_id,
        )

        evidence_id = f"{AI_PROJECT_SNAPSHOT_EVIDENCE_PREFIX}:{snapshot.project_id}"

        data = snapshot.model_dump(
            mode="json",
            include={
                "project_id",
                "generated_at",
                "total_tasks",
                "completed_tasks",
                "blocked_tasks",
                "overdue_tasks",
                "completion_percent",
                "open_issues",
                "open_pull_requests",
                "github_last_synced_at",
            },
        )

        payload = {
            "scope": "project",
            "evidence_id": evidence_id,
            "data": data,
            "github_data_note": (
                "Null GitHub metrics mean unavailable or not authorized, not zero."
            ),
        }

        return EngineeringContext(
            context=json.dumps(payload, sort_keys=True),
            evidence_ids=frozenset({evidence_id}),
        )
