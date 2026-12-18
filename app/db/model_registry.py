from app.ai.conversations.models import (
    AIConversation,
    AIConversationMessage,
)
from app.ai.conversations.rate_limit_models import AIGenerationState
from app.db.base import Base
from app.modules.audit.models import AuditLog
from app.modules.auth.models import ActionToken, AuthSession
from app.modules.github.models import GitHubItem, GitHubRepository
from app.modules.permissions.models import Permission
from app.modules.projects.models import Project, Sprint
from app.modules.roles.models import Role, RolePermission, UserRole
from app.modules.tasks.models import Task, TaskDependency
from app.modules.teams.models import Team, TeamMembership
from app.modules.users.models import User

__all__ = [
    "AIConversation",
    "AIConversationMessage",
    "AIGenerationState",
    "ActionToken",
    "AuditLog",
    "AuthSession",
    "GitHubItem",
    "GitHubRepository",
    "Permission",
    "Project",
    "Role",
    "RolePermission",
    "Sprint",
    "Task",
    "TaskDependency",
    "Team",
    "TeamMembership",
    "User",
    "UserRole",
    "metadata",
]


metadata = Base.metadata
