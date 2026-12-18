from enum import StrEnum


class PermissionScope(StrEnum):
    """Represent the supported resource access scopes."""

    GLOBAL = "global"
    TEAM = "team"
    ASSIGNED = "assigned"
    OWN = "own"
