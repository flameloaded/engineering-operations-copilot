from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.shared.constants import GITHUB_NAME_PATTERN


class RepositoryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    owner: str = Field(pattern=GITHUB_NAME_PATTERN)
    name: str = Field(pattern=GITHUB_NAME_PATTERN)


class RepositoryView(RepositoryInput):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    project_id: UUID
    last_synced_at: datetime | None


class ItemView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    number: int
    kind: str
    title: str
    state: str
    source_updated_at: datetime
