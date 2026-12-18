from enum import StrEnum


class TeamStatus(StrEnum):
    """Represent the supported engineering team lifecycle states."""

    ACTIVE = "active"
    ARCHIVED = "archived"


class TeamMembershipStatus(StrEnum):
    """Represent the supported team membership lifecycle states."""

    ACTIVE = "active"
    INACTIVE = "inactive"
