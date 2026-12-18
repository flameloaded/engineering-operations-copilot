from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.shared.constants import DESCRIPTION_MAX_LENGTH, TITLE_MAX_LENGTH


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    team_id: UUID
    name: str = Field(min_length=1, max_length=TITLE_MAX_LENGTH)
    description: str | None = Field(default=None, max_length=DESCRIPTION_MAX_LENGTH)
    due_date: date | None = None


class ProjectView(ProjectCreate):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    status: Literal["active", "completed", "archived"]


class ProjectStatusInput(BaseModel):
    status: Literal["active", "completed", "archived"]


class SprintCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=TITLE_MAX_LENGTH)
    starts_on: date
    ends_on: date


class SprintView(SprintCreate):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    project_id: UUID
