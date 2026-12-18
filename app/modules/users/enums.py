from enum import StrEnum


class UserStatus(StrEnum):
    """Represent the supported account lifecycle states."""

    PENDING = "pending"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    DEACTIVATED = "deactivated"
