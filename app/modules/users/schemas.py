from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.modules.users.enums import UserStatus
from app.shared.constants import USER_DISPLAY_NAME_MAX_LENGTH, USER_EMAIL_MAX_LENGTH


class UserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    email: str = Field(max_length=USER_EMAIL_MAX_LENGTH)
    display_name: str | None = Field(
        default=None, max_length=USER_DISPLAY_NAME_MAX_LENGTH
    )
    team_id: UUID


class UserView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    email: str
    display_name: str | None
    status: UserStatus
    is_system_only: bool


class UserStatusInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: UserStatus


class InvitationView(BaseModel):
    user: UserView
    activation_token: str
