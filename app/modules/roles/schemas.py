from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.modules.roles.enums import RoleAssignmentScope
from app.shared.constants import (
    DESCRIPTION_MAX_LENGTH,
    PAGE_SIZE,
    ROLE_KEY_MAX_LENGTH,
    ROLE_KEY_PATTERN,
    ROLE_NAME_MAX_LENGTH,
)


class RoleCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    key: str = Field(max_length=ROLE_KEY_MAX_LENGTH, pattern=ROLE_KEY_PATTERN)
    name: str = Field(min_length=1, max_length=ROLE_NAME_MAX_LENGTH)
    description: str | None = Field(default=None, max_length=DESCRIPTION_MAX_LENGTH)
    assignment_scope: RoleAssignmentScope


class RoleView(RoleCreate):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    is_system: bool


class PermissionSet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    codes: set[str] = Field(max_length=PAGE_SIZE)


class AssignmentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role_id: UUID
    team_id: UUID | None = None


class AssignmentView(AssignmentInput):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    user_id: UUID
    assignment_scope: RoleAssignmentScope
