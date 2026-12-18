"""Business-rule regressions using real models and mocked database I/O."""

import asyncio
from datetime import UTC, date, datetime
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, ForbiddenError, NotFoundError
from app.modules.auth.service import AuthService
from app.modules.github.client import GitHubSourceItem
from app.modules.github.models import GitHubRepository
from app.modules.github.schemas import RepositoryInput
from app.modules.github.service import GitHubService
from app.modules.intelligence.service import IntelligenceService
from app.modules.permissions.models import Permission
from app.modules.permissions.policy import PERMISSION_CODES, Grant, Principal
from app.modules.projects.models import Project, Sprint
from app.modules.projects.schemas import ProjectCreate, SprintCreate
from app.modules.projects.service import ProjectService
from app.modules.roles.enums import RoleAssignmentScope
from app.modules.roles.models import Role, RolePermission, UserRole
from app.modules.roles.schemas import AssignmentInput, RoleCreate
from app.modules.roles.service import RoleService
from app.modules.tasks.models import Task, TaskDependency
from app.modules.tasks.schemas import TaskCreate
from app.modules.tasks.service import TaskService
from app.modules.teams.enums import TeamMembershipStatus, TeamStatus
from app.modules.teams.models import Team, TeamMembership
from app.modules.teams.schemas import MembershipInput
from app.modules.teams.service import TeamService
from app.modules.users.enums import UserStatus
from app.modules.users.models import User
from app.modules.users.schemas import UserCreate
from app.modules.users.service import UserService


@pytest.fixture
def session():
    session = MagicMock(spec=AsyncSession)
    session.add.side_effect = lambda item: setattr(item, "id", item.id or uuid4())
    return session


@pytest.fixture
def admin():
    return Principal(
        uuid4(),
        frozenset(),
        frozenset(
            Grant(code, None) for code in PERMISSION_CODES if code.endswith(":global")
        ),
        True,
    )


@pytest.fixture
def team():
    return Team(id=uuid4(), status=TeamStatus.ACTIVE)


@pytest.fixture
def project(team):
    return Project(id=uuid4(), team_id=team.id, status="active")


def scalar_results(session, rows):
    result = MagicMock()
    result.all.return_value = rows
    session.scalars.return_value = result


@pytest.mark.parametrize("scope", ["global", "team", "none"])
@pytest.mark.parametrize("resource", ["team", "project"])
def test_list_scope_query(session, team, scope, resource):
    other = uuid4()
    grants = (
        frozenset()
        if scope == "none"
        else frozenset(
            {Grant(f"{resource}:read:{scope}", team.id if scope == "team" else None)}
        )
    )
    actor = Principal(uuid4(), frozenset({team.id, other}), grants)
    service = TeamService(session) if resource == "team" else ProjectService(session)
    scalar_results(session, [])
    assert asyncio.run(service.list(actor, 0, 20)) == []
    compiled = session.scalars.call_args.args[0].compile(dialect=postgresql.dialect())
    if scope == "global":
        assert "WHERE" not in str(compiled)
    else:
        assert "WHERE" in str(compiled)
        assert ([team.id] if scope == "team" else []) in compiled.params.values()


@pytest.mark.parametrize(
    "case", ["missing", "archived_project", "missing_team", "archived_team"]
)
def test_project_write_rejects_invalid_context(session, admin, team, project, case):
    session.scalar.return_value = None if case == "missing" else project
    session.get.return_value = None if case == "missing_team" else team
    if case == "archived_project":
        project.status = "archived"
    if case == "archived_team":
        team.status = TeamStatus.ARCHIVED
    with pytest.raises(NotFoundError if case == "missing" else BadRequestError):
        asyncio.run(
            ProjectService(session).get(
                admin, project.id, "project:manage", writable=True
            )
        )


def test_project_create_requires_active_team(session, admin):
    session.get.return_value = None
    with pytest.raises(BadRequestError):
        asyncio.run(
            ProjectService(session).create(
                admin, ProjectCreate(team_id=uuid4(), name="API")
            )
        )
    session.add.assert_not_called()


@pytest.mark.parametrize("valid", [True, False])
def test_sprint_dates(session, admin, team, project, valid):
    session.scalar.return_value = project
    session.get.return_value = team
    payload = SprintCreate(
        name="Sprint",
        starts_on=date(2026, 1, 2),
        ends_on=date(2026, 1, 3 if valid else 1),
    )
    if valid:
        sprint = asyncio.run(
            ProjectService(session).create_sprint(admin, project.id, payload)
        )
        assert sprint.project_id == project.id
        assert sprint.starts_on == payload.starts_on
    else:
        with pytest.raises(BadRequestError):
            asyncio.run(
                ProjectService(session).create_sprint(admin, project.id, payload)
            )
        session.add.assert_not_called()


@pytest.mark.parametrize(
    "case",
    ["missing_user", "missing_team", "archived_team", "inactive_lead", "new", "remove"],
)
def test_membership_rules(session, admin, team, case):
    user = User(id=uuid4())
    existing = TeamMembership(
        id=uuid4(), user_id=user.id, team_id=team.id, status=TeamMembershipStatus.ACTIVE
    )
    session.scalar.side_effect = [
        None if case == "missing_user" else user,
        existing if case == "remove" else None,
    ]
    session.get.return_value = None if case == "missing_team" else team
    if case == "archived_team":
        team.status = TeamStatus.ARCHIVED
    payload = MembershipInput(
        user_id=user.id,
        status=TeamMembershipStatus.INACTIVE
        if case in {"inactive_lead", "remove"}
        else TeamMembershipStatus.ACTIVE,
        is_lead=case == "inactive_lead",
    )
    if case in {"new", "remove"}:
        result = asyncio.run(
            TeamService(session).set_membership(admin, team.id, payload)
        )
        assert result.status is payload.status
        assert result.user_id == user.id
        if case == "remove":
            assert result is existing
            assert "DELETE FROM user_roles" in str(session.execute.call_args.args[0])
    else:
        with pytest.raises(
            NotFoundError if case.startswith("missing") else BadRequestError
        ):
            asyncio.run(TeamService(session).set_membership(admin, team.id, payload))
        session.add.assert_not_called()


@pytest.mark.parametrize("key", ["super_admin", "reviewer"])
def test_create_role_protects_system_key(session, admin, key):
    payload = RoleCreate(
        key=key, name="Reviewer", assignment_scope=RoleAssignmentScope.TEAM
    )
    if key == "super_admin":
        with pytest.raises(ForbiddenError):
            asyncio.run(RoleService(session).create(admin, payload))
        session.add.assert_not_called()
    else:
        role = asyncio.run(RoleService(session).create(admin, payload))
        assert role.key == key
        assert not role.is_system


@pytest.mark.parametrize(
    "case", ["missing", "protected", "unknown_code", "global_code", "unseeded", "valid"]
)
def test_role_permission_update(session, admin, case):
    role = Role(
        id=uuid4(),
        is_system=case == "protected",
        assignment_scope=RoleAssignmentScope.TEAM,
    )
    session.scalar.return_value = None if case == "missing" else role
    code = {
        "unknown_code": "unknown:read:team",
        "global_code": "user:manage:global",
    }.get(case, "task:read:team")
    permission = Permission(id=uuid4(), code=code)
    scalar_results(session, [] if case == "unseeded" else [permission])
    service = RoleService(session)
    if case == "valid":
        assert asyncio.run(service.set_permissions(admin, role.id, {code})) == [code]
        mapping = session.add_all.call_args.args[0][0]
        assert isinstance(mapping, RolePermission)
        assert mapping.permission_id == permission.id
    else:
        error = {"missing": NotFoundError, "protected": ForbiddenError}.get(
            case, BadRequestError
        )
        with pytest.raises(error):
            asyncio.run(service.set_permissions(admin, role.id, {code}))
        session.add_all.assert_not_called()


@pytest.mark.parametrize(
    "case", ["missing_user", "wrong_scope", "no_membership", "global", "team"]
)
def test_role_assignment_context(session, admin, team, case):
    user = User(id=uuid4())
    role = Role(
        id=uuid4(),
        assignment_scope=RoleAssignmentScope.GLOBAL
        if case == "global"
        else RoleAssignmentScope.TEAM,
        is_system=False,
    )
    session.scalar.side_effect = [
        None if case == "missing_user" else user,
        role,
        None if case == "no_membership" else TeamMembership(),
    ]
    payload = AssignmentInput(
        role_id=role.id, team_id=None if case in {"global", "wrong_scope"} else team.id
    )
    if case in {"global", "team"}:
        result = asyncio.run(RoleService(session).assign(admin, user.id, payload))
        assert result.team_id == payload.team_id
        assert result.assignment_scope is role.assignment_scope
    else:
        with pytest.raises(
            NotFoundError if case == "missing_user" else BadRequestError
        ):
            asyncio.run(RoleService(session).assign(admin, user.id, payload))
        session.add.assert_not_called()


@pytest.mark.parametrize("exists", [True, False])
def test_revoke_assignment(session, admin, exists):
    assignment = UserRole(id=uuid4(), user_id=uuid4(), role_id=uuid4())
    session.scalar.side_effect = [assignment if exists else None, Role(is_system=False)]
    if exists:
        asyncio.run(
            RoleService(session).revoke(admin, assignment.user_id, assignment.id)
        )
        session.delete.assert_awaited_once_with(assignment)
    else:
        with pytest.raises(NotFoundError):
            asyncio.run(
                RoleService(session).revoke(admin, assignment.user_id, assignment.id)
            )
        session.delete.assert_not_awaited()


@pytest.mark.parametrize(
    "case", ["own", "other", "missing", "system", "protected", "normal"]
)
def test_manageable_user_protection(session, admin, case):
    user = User(
        id=admin.user_id if case == "own" else uuid4(), is_system_only=case == "system"
    )
    session.scalar.side_effect = [
        None if case == "missing" else user,
        uuid4() if case == "protected" else None,
    ]
    actor = Principal(uuid4(), frozenset(), frozenset()) if case == "other" else admin
    if case == "normal":
        assert asyncio.run(UserService(session).manageable_user(actor, user.id)) is user
    else:
        with pytest.raises(NotFoundError if case == "missing" else ForbiddenError):
            asyncio.run(UserService(session).manageable_user(actor, user.id))


@pytest.mark.parametrize(
    "target", [UserStatus.PENDING, UserStatus.ACTIVE, UserStatus.SUSPENDED]
)
def test_account_transition(session, admin, target):
    user = User(
        id=uuid4(), status=UserStatus.PENDING, is_system_only=False, password_hash=None
    )
    session.scalar.side_effect = [user, None]
    if target == UserStatus.SUSPENDED:
        assert (
            asyncio.run(
                UserService(session).change_status(admin, user.id, target)
            ).status
            is target
        )
        assert "UPDATE auth_sessions" in str(session.execute.call_args.args[0])
    else:
        with pytest.raises(BadRequestError):
            asyncio.run(UserService(session).change_status(admin, user.id, target))
        assert user.status is UserStatus.PENDING


@pytest.mark.parametrize(
    ("status", "purpose", "valid"),
    [
        (UserStatus.PENDING, "invite", True),
        (UserStatus.ACTIVE, "reset", True),
        (UserStatus.ACTIVE, "invite", False),
        (UserStatus.PENDING, "reset", False),
    ],
)
def test_recovery_state(session, admin, monkeypatch, status, purpose, valid):
    user = User(id=uuid4(), status=status, is_system_only=False)
    session.scalar.side_effect = [user, None]
    issue = AsyncMock(return_value="synthetic-token")
    monkeypatch.setattr(AuthService, "issue_action", issue)
    if valid:
        assert (
            asyncio.run(UserService(session).issue_recovery(admin, user.id, purpose))
            == "synthetic-token"
        )
        issue.assert_awaited_once_with(user, purpose)
    else:
        with pytest.raises(BadRequestError):
            asyncio.run(UserService(session).issue_recovery(admin, user.id, purpose))
        issue.assert_not_awaited()


def test_invitation_requires_active_team(session, admin):
    session.get.return_value = None
    with pytest.raises(BadRequestError):
        asyncio.run(
            UserService(session).invite(
                admin, UserCreate(email="a@example.com", team_id=uuid4())
            )
        )
    session.add.assert_not_called()


@pytest.mark.parametrize("case", ["none", "missing", "active"])
def test_task_assignee_validation(session, project, case):
    session.scalar.return_value = uuid4() if case == "active" else None
    service = TaskService(session)
    if case == "missing":
        with pytest.raises(BadRequestError):
            asyncio.run(service.verify_assignee(project, uuid4()))
    else:
        asyncio.run(
            service.verify_assignee(project, None if case == "none" else uuid4())
        )
    if case == "none":
        session.scalar.assert_not_awaited()


@pytest.mark.parametrize("valid", [True, False])
def test_task_sprint_belongs_to_project(session, admin, team, project, valid):
    session.scalar.return_value = project
    sprint = Sprint(id=uuid4(), project_id=project.id if valid else uuid4())
    session.get.side_effect = [team, sprint]
    payload = TaskCreate(title="Task", sprint_id=sprint.id)
    if valid:
        task = asyncio.run(TaskService(session).create(admin, project.id, payload))
        assert task.sprint_id == sprint.id
    else:
        with pytest.raises(BadRequestError):
            asyncio.run(TaskService(session).create(admin, project.id, payload))
        session.add.assert_not_called()


@pytest.mark.parametrize("case", ["missing", "cross_project", "cycle", "valid"])
def test_dependency_rules(session, admin, team, project, case):
    task = Task(id=uuid4(), project_id=project.id)
    other = Task(
        id=uuid4(), project_id=uuid4() if case == "cross_project" else project.id
    )
    session.get.side_effect = [None if case == "missing" else task, team, other]
    session.scalar.return_value = project
    session.execute.return_value = [(other.id, task.id)] if case == "cycle" else []
    if case == "valid":
        result = asyncio.run(TaskService(session).dependency(admin, task.id, other.id))
        assert isinstance(result, TaskDependency)
        assert result.depends_on_id == other.id
    else:
        with pytest.raises(NotFoundError if case == "missing" else BadRequestError):
            asyncio.run(TaskService(session).dependency(admin, task.id, other.id))
        session.add.assert_not_called()


@pytest.mark.parametrize(
    "case",
    ["blocked", "not_owner", "archived_project", "archived_team", "owner", "manager"],
)
def test_task_status_rules(session, admin, team, project, case):
    actor = (
        Principal(
            uuid4(),
            frozenset({team.id}),
            frozenset({Grant("task:update:own", team.id)}),
        )
        if case in {"not_owner", "owner"}
        else admin
    )
    task = Task(
        id=uuid4(),
        project_id=project.id,
        status="todo",
        assignee_id=actor.user_id if case == "owner" else uuid4(),
    )
    if case == "archived_project":
        project.status = "archived"
    if case == "archived_team":
        team.status = TeamStatus.ARCHIVED
    session.get.side_effect = [task, team]
    session.scalar.side_effect = [project, uuid4() if case == "blocked" else None]
    if case in {"owner", "manager"}:
        assert (
            asyncio.run(
                TaskService(session).change_status(actor, task.id, "done")
            ).status
            == "done"
        )
    else:
        with pytest.raises(ForbiddenError if case == "not_owner" else BadRequestError):
            asyncio.run(TaskService(session).change_status(actor, task.id, "done"))
        assert task.status == "todo"


@pytest.mark.parametrize("has_repo", [True, False])
def test_snapshot_github_data(session, admin, project, has_repo):
    repo = (
        GitHubRepository(id=uuid4(), last_synced_at=datetime.now(UTC))
        if has_repo
        else None
    )
    session.scalar.side_effect = [project, 2, repo]
    github_counts = MagicMock()
    github_counts.tuples.return_value.all.return_value = [
        ("issue", 3),
        ("pull_request", 1),
    ]
    session.execute.side_effect = [
        [("done", 2), ("blocked", 1), ("todo", 1)],
        github_counts,
    ]
    result = asyncio.run(IntelligenceService(session).snapshot(admin, project.id))
    assert result.total_tasks == 4
    assert result.completion_percent == 50
    assert result.blocked_tasks == 1
    assert result.overdue_tasks == 2
    assert result.open_issues == (3 if has_repo else None)
    assert result.open_pull_requests == (1 if has_repo else None)


def test_github_register_and_sync(session, admin, team, project, monkeypatch):
    session.scalar.return_value = project
    session.get.return_value = team
    service = GitHubService(session)
    repo = asyncio.run(
        service.register(
            admin, project.id, RepositoryInput(owner="Example", name="API")
        )
    )
    assert repo.owner == "example"
    assert repo.name == "api"
    session.scalar.side_effect = [project, repo]
    items = [
        GitHubSourceItem(
            number=1, title="Issue", state="open", updated_at=datetime.now(UTC)
        ),
        GitHubSourceItem(
            number=2,
            title="PR",
            state="open",
            updated_at=datetime.now(UTC),
            pull_request={},
        ),
    ]
    monkeypatch.setattr(
        "app.modules.github.service.fetch_items", lambda owner, name: items
    )
    assert asyncio.run(service.sync(admin, project.id)) == 2
    assert repo.last_synced_at is not None
    statements = [
        call.args[0].compile(dialect=postgresql.dialect())
        for call in session.execute.call_args_list
    ]
    assert all("ON CONFLICT" in str(statement) for statement in statements)
    assert [statement.params["kind"] for statement in statements] == [
        "issue",
        "pull_request",
    ]
