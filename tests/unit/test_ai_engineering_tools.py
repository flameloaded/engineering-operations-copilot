import asyncio
import json
from datetime import UTC, datetime
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.tools.engineering import EngineeringDataTools
from app.core.exceptions import ForbiddenError, NotFoundError
from app.modules.github.models import GitHubRepository
from app.modules.permissions.policy import Grant, Principal
from app.modules.projects.models import Project


@pytest.fixture
def session() -> MagicMock:
    """Provide a mocked asynchronous database session."""

    return MagicMock(spec=AsyncSession)


@pytest.fixture
def project() -> Project:
    """Provide an example engineering project."""

    return Project(
        id=uuid4(),
        team_id=uuid4(),
        name="Backend platform",
        status="active",
    )


def make_actor(
    team_id: UUID,
    *actions: str,
) -> Principal:
    """Construct a principal with selected team permissions."""

    return Principal(
        user_id=uuid4(),
        memberships=frozenset({team_id}),
        grants=frozenset(Grant(f"{action}:team", team_id) for action in actions),
    )


def test_authorized_project_context(
    session: MagicMock,
    project: Project,
) -> None:
    actor = make_actor(
        project.team_id,
        "report:read",
        "task:read",
    )

    session.scalar.side_effect = [project, 1]

    session.execute.return_value = [
        ("done", 3),
        ("blocked", 1),
    ]

    result = asyncio.run(
        EngineeringDataTools(
            session,
            actor,
            project.id,
        ).get_project_context()
    )

    payload = json.loads(result.context)

    data = payload["data"]

    evidence_id = f"project_snapshot:{project.id}"

    assert payload["scope"] == "project"

    assert payload["evidence_id"] == evidence_id

    assert result.evidence_ids == frozenset({evidence_id})

    assert data["project_id"] == str(project.id)

    assert data["total_tasks"] == 4
    assert data["completed_tasks"] == 3
    assert data["blocked_tasks"] == 1
    assert data["overdue_tasks"] == 1

    assert data["completion_percent"] == 75.0

    assert data["open_issues"] is None
    assert data["open_pull_requests"] is None
    assert data["github_last_synced_at"] is None

    assert set(data) == {
        "project_id",
        "generated_at",
        "total_tasks",
        "completed_tasks",
        "blocked_tasks",
        "overdue_tasks",
        "completion_percent",
        "open_issues",
        "open_pull_requests",
        "github_last_synced_at",
    }

    assert session.scalar.await_count == 2

    session.execute.assert_awaited_once()

    session.add.assert_not_called()
    session.flush.assert_not_called()
    session.commit.assert_not_called()
    session.delete.assert_not_called()


def test_global_report_access(
    session: MagicMock,
    project: Project,
) -> None:
    actor = Principal(
        user_id=uuid4(),
        memberships=frozenset(),
        grants=frozenset(
            {
                Grant("report:read:global", None),
                Grant("task:read:global", None),
            }
        ),
    )

    session.scalar.side_effect = [project, 0]

    session.execute.return_value = [
        ("done", 1),
    ]

    result = asyncio.run(
        EngineeringDataTools(
            session,
            actor,
            project.id,
        ).get_project_context()
    )

    assert json.loads(result.context)["data"]["completed_tasks"] == 1


@pytest.mark.parametrize(
    "case",
    [
        "no_report",
        "no_task",
        "other_team",
    ],
)
def test_unauthorized_project_context(
    session: MagicMock,
    project: Project,
    case: str,
) -> None:
    if case == "no_report":
        actor = make_actor(
            project.team_id,
            "task:read",
        )

    elif case == "no_task":
        actor = make_actor(
            project.team_id,
            "report:read",
        )

    else:
        actor = make_actor(
            uuid4(),
            "report:read",
            "task:read",
        )

    session.scalar.return_value = project

    with pytest.raises(ForbiddenError):
        asyncio.run(
            EngineeringDataTools(
                session,
                actor,
                project.id,
            ).get_project_context()
        )

    session.scalar.assert_awaited_once()

    session.execute.assert_not_called()


def test_missing_project(
    session: MagicMock,
    project: Project,
) -> None:
    actor = make_actor(
        project.team_id,
        "report:read",
        "task:read",
    )

    session.scalar.return_value = None

    with pytest.raises(NotFoundError):
        asyncio.run(
            EngineeringDataTools(
                session,
                actor,
                project.id,
            ).get_project_context()
        )

    session.execute.assert_not_called()


def test_authorized_github_metrics(
    session: MagicMock,
    project: Project,
) -> None:
    actor = make_actor(
        project.team_id,
        "report:read",
        "task:read",
        "github:read",
    )

    synced_at = datetime(
        2026,
        1,
        1,
        tzinfo=UTC,
    )

    repo = GitHubRepository(
        id=uuid4(),
        last_synced_at=synced_at,
    )

    session.scalar.side_effect = [
        project,
        0,
        repo,
    ]

    github_rows = MagicMock()

    github_rows.tuples.return_value.all.return_value = [
        ("issue", 3),
    ]

    session.execute.side_effect = [
        [("done", 2)],
        github_rows,
    ]

    result = asyncio.run(
        EngineeringDataTools(
            session,
            actor,
            project.id,
        ).get_project_context()
    )

    data = json.loads(result.context)["data"]

    assert data["open_issues"] == 3
    assert data["open_pull_requests"] == 0

    assert datetime.fromisoformat(data["github_last_synced_at"]) == synced_at

    assert session.execute.await_count == 2


@pytest.mark.parametrize(
    "has_repository",
    [
        False,
        True,
    ],
)
def test_unavailable_github_metrics(
    session: MagicMock,
    project: Project,
    has_repository: bool,
) -> None:
    actor = make_actor(
        project.team_id,
        "report:read",
        "task:read",
        "github:read",
    )

    repo = (
        GitHubRepository(
            id=uuid4(),
            last_synced_at=None,
        )
        if has_repository
        else None
    )

    session.scalar.side_effect = [
        project,
        0,
        repo,
    ]

    session.execute.return_value = [
        ("done", 2),
    ]

    result = asyncio.run(
        EngineeringDataTools(
            session,
            actor,
            project.id,
        ).get_project_context()
    )

    data = json.loads(result.context)["data"]

    assert data["open_issues"] is None

    assert data["open_pull_requests"] is None

    assert data["github_last_synced_at"] is None

    session.execute.assert_awaited_once()


def test_empty_project(
    session: MagicMock,
    project: Project,
) -> None:
    actor = make_actor(
        project.team_id,
        "report:read",
        "task:read",
    )

    session.scalar.side_effect = [
        project,
        0,
    ]

    session.execute.return_value = []

    result = asyncio.run(
        EngineeringDataTools(
            session,
            actor,
            project.id,
        ).get_project_context()
    )

    data = json.loads(result.context)["data"]

    assert data["total_tasks"] == 0

    assert data["completed_tasks"] == 0

    assert data["completion_percent"] == 0.0
