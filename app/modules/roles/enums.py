from enum import StrEnum


class RoleAssignmentScope(StrEnum):
    """Represent where a role can be assigned."""

    GLOBAL = "global"
    TEAM = "team"
