from dataclasses import dataclass
from uuid import UUID

from app.core.exceptions import ForbiddenError

# Registered capabilities, not arbitrary user-provided permission strings.
GLOBAL_RESOURCES = (
    "user:read",
    "user:invite",
    "user:manage",
    "team:read",
    "team:manage",
    "role:read",
    "role:manage",
    "audit:read",
    "project:read",
    "project:manage",
    "task:read",
    "task:manage",
    "github:read",
    "github:manage",
    "report:read",
)
TEAM_RESOURCES = (
    "team:read",
    "project:read",
    "project:manage",
    "task:read",
    "task:manage",
    "github:read",
    "report:read",
)
PERMISSION_CODES = frozenset(
    {
        *(f"{p}:global" for p in GLOBAL_RESOURCES),
        *(f"{p}:team" for p in TEAM_RESOURCES),
        "task:update:own",
    }
)


@dataclass(frozen=True)
class Grant:
    code: str
    team_id: UUID | None


@dataclass(frozen=True)
class Principal:
    user_id: UUID
    memberships: frozenset[UUID]
    grants: frozenset[Grant]
    system_admin: bool = False

    def allows(
        self, action: str, *, team_id: UUID | None = None, owner_id: UUID | None = None
    ) -> bool:
        if (
            action + ":global" in PERMISSION_CODES
            and Grant(action + ":global", None) in self.grants
        ):
            return True
        if team_id is None or team_id not in self.memberships:
            return False
        if action + ":team" in PERMISSION_CODES and any(
            Grant(action + ":team", scope) in self.grants for scope in (None, team_id)
        ):
            return True
        return (
            owner_id == self.user_id
            and action + ":own" in PERMISSION_CODES
            and any(
                Grant(action + ":own", scope) in self.grants
                for scope in (None, team_id)
            )
        )

    def require(
        self, action: str, *, team_id: UUID | None = None, owner_id: UUID | None = None
    ) -> None:
        if not self.allows(action, team_id=team_id, owner_id=owner_id):
            raise ForbiddenError()

    def require_admin(self) -> None:
        if not self.system_admin:
            raise ForbiddenError()
