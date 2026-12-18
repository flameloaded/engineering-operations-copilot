from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.modules.teams.enums import TeamMembershipStatus, TeamStatus
from app.shared.constants import (
    DESCRIPTION_MAX_LENGTH,
    TEAM_NAME_MAX_LENGTH,
    TEAM_SLUG_MAX_LENGTH,
    TEAM_SLUG_PATTERN,
)


class TeamCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=TEAM_NAME_MAX_LENGTH)
    slug: str = Field(max_length=TEAM_SLUG_MAX_LENGTH, pattern=TEAM_SLUG_PATTERN)
    description: str | None = Field(default=None, max_length=DESCRIPTION_MAX_LENGTH)


class TeamView(TeamCreate):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    status: TeamStatus


class MembershipInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_id: UUID
    status: TeamMembershipStatus = TeamMembershipStatus.ACTIVE
    is_lead: bool = False


class MembershipView(MembershipInput):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    team_id: UUID
