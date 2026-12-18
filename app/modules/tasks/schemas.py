from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.shared.constants import DESCRIPTION_MAX_LENGTH, TITLE_MAX_LENGTH

TaskStatus = Literal["todo", "in_progress", "blocked", "done"]


class TaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=TITLE_MAX_LENGTH)
    description: str | None = Field(default=None, max_length=DESCRIPTION_MAX_LENGTH)
    sprint_id: UUID | None = None
    assignee_id: UUID | None = None
    due_date: date | None = None
    github_number: int | None = Field(default=None, gt=0)


class TaskView(TaskCreate):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    project_id: UUID
    status: TaskStatus


class TaskStatusInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: TaskStatus


class TaskAssign(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assignee_id: UUID | None


class DependencyInput(BaseModel):
    depends_on_id: UUID


class DependencyView(DependencyInput):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    task_id: UUID
