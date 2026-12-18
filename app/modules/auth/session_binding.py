from dataclasses import dataclass, field
from hmac import compare_digest
from typing import Self
from uuid import UUID

from app.modules.permissions.policy import Principal


@dataclass(frozen=True, kw_only=True)
class SessionBoundPrincipal(Principal):
    """Associate an authenticated principal with an access session."""

    auth_session_id: UUID

    access_digest: str = field(repr=False)

    @classmethod
    def bind(
        cls,
        principal: Principal,
        *,
        auth_session_id: UUID,
        access_digest: str,
    ) -> Self:
        """Create a principal bound to a server-verified session."""

        return cls(
            user_id=principal.user_id,
            memberships=principal.memberships,
            grants=principal.grants,
            system_admin=principal.system_admin,
            auth_session_id=auth_session_id,
            access_digest=access_digest,
        )

    def matches_session(
        self,
        other: Principal,
    ) -> bool:
        """Check whether principals represent the same access credential."""

        return (
            isinstance(other, SessionBoundPrincipal)
            and self.user_id == other.user_id
            and self.auth_session_id == other.auth_session_id
            and compare_digest(
                self.access_digest,
                other.access_digest,
            )
        )
