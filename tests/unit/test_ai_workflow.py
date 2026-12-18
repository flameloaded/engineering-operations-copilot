import asyncio
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.ai.enums import RiskSeverity
from app.ai.exceptions import (
    AIExecutionError,
    AIInvalidEvidenceError,
)
from app.ai.schemas import (
    EngineeringAIResponse,
    EngineeringFinding,
    EngineeringQuestion,
    EngineeringRisk,
)
from app.ai.tools.engineering import EngineeringContext
from app.ai.workflows.engineering import EngineeringWorkflow
from app.core.exceptions import ForbiddenError, NotFoundError
from app.shared.constants import (
    AI_PROJECT_SNAPSHOT_EVIDENCE_PREFIX,
)


@pytest.fixture
def question() -> EngineeringQuestion:
    """Provide an engineering analysis question."""

    return EngineeringQuestion(
        question="What is the project completion rate?",
    )


@pytest.fixture
def engineering_context() -> EngineeringContext:
    """Provide an authorized engineering context."""

    evidence_id = f"{AI_PROJECT_SNAPSHOT_EVIDENCE_PREFIX}:{uuid4()}"

    return EngineeringContext(
        context="The project has 20 tasks and 15 are completed.",
        evidence_ids=frozenset({evidence_id}),
    )


@pytest.fixture
def response(
    engineering_context: EngineeringContext,
) -> EngineeringAIResponse:
    """Provide a valid structured engineering response."""

    evidence_id = next(iter(engineering_context.evidence_ids))

    return EngineeringAIResponse(
        summary="The project is 75% complete.",
        findings=[
            EngineeringFinding(
                description="15 of 20 tasks are completed.",
                evidence_ids=[evidence_id],
            ),
        ],
        risks=[
            EngineeringRisk(
                description="Five tasks remain outstanding.",
                severity=RiskSeverity.UNKNOWN,
                evidence_ids=[evidence_id],
            ),
        ],
        recommendations=[
            "Review the remaining tasks.",
        ],
        limitations=[
            "Individual task deadlines are unavailable.",
        ],
    )


def test_workflow_runs_nodes_in_order(
    question: EngineeringQuestion,
    engineering_context: EngineeringContext,
    response: EngineeringAIResponse,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify graph execution follows the approved sequence."""

    events: list[str] = []

    async def retrieve_context() -> EngineeringContext:
        events.append("retrieve_context")

        return engineering_context

    async def generate_response(
        received_question: EngineeringQuestion,
        received_context: EngineeringContext,
    ) -> EngineeringAIResponse:
        events.append("generate_response")

        assert received_question == question

        assert received_context == engineering_context

        return response

    def validate_evidence(
        response: EngineeringAIResponse,
        allowed_evidence_ids: frozenset[str],
    ) -> None:
        events.append("validate_evidence")

        from app.ai.validators import (
            validate_response_evidence,
        )

        validate_response_evidence(
            response=response,
            allowed_evidence_ids=allowed_evidence_ids,
        )

    monkeypatch.setattr(
        "app.ai.workflows.engineering.validate_response_evidence",
        validate_evidence,
    )

    workflow = EngineeringWorkflow(
        retrieve_context=retrieve_context,
        generate_response=generate_response,
    )

    result = asyncio.run(workflow.run(question))

    assert result == response

    assert events == [
        "retrieve_context",
        "generate_response",
        "validate_evidence",
    ]


@pytest.mark.parametrize(
    "field",
    [
        "findings",
        "risks",
    ],
)
def test_workflow_rejects_unknown_evidence(
    question: EngineeringQuestion,
    engineering_context: EngineeringContext,
    response: EngineeringAIResponse,
    field: str,
) -> None:
    """Route invalid evidence to the rejection node."""

    if field == "findings":
        response.findings[0].evidence_ids.append("unauthorized-evidence")

    else:
        response.risks[0].evidence_ids.append("unauthorized-evidence")

    retrieve_context = AsyncMock(
        return_value=engineering_context,
    )

    generate_response = AsyncMock(
        return_value=response,
    )

    workflow = EngineeringWorkflow(
        retrieve_context=retrieve_context,
        generate_response=generate_response,
    )

    with pytest.raises(AIInvalidEvidenceError):
        asyncio.run(workflow.run(question))

    retrieve_context.assert_awaited_once_with()

    generate_response.assert_awaited_once_with(
        question,
        engineering_context,
    )


@pytest.mark.parametrize(
    "error_type",
    [
        ForbiddenError,
        NotFoundError,
    ],
)
def test_context_error_stops_workflow(
    question: EngineeringQuestion,
    error_type: type[Exception],
) -> None:
    """Stop the graph when context retrieval fails."""

    retrieve_context = AsyncMock(
        side_effect=error_type(),
    )

    generate_response = AsyncMock()

    workflow = EngineeringWorkflow(
        retrieve_context=retrieve_context,
        generate_response=generate_response,
    )

    with pytest.raises(error_type):
        asyncio.run(workflow.run(question))

    retrieve_context.assert_awaited_once_with()

    generate_response.assert_not_awaited()


def test_generation_error_stops_workflow(
    question: EngineeringQuestion,
    engineering_context: EngineeringContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stop execution when response generation fails."""

    retrieve_context = AsyncMock(
        return_value=engineering_context,
    )

    generate_response = AsyncMock(
        side_effect=AIExecutionError(),
    )

    validate_evidence = MagicMock()

    monkeypatch.setattr(
        "app.ai.workflows.engineering.validate_response_evidence",
        validate_evidence,
    )

    workflow = EngineeringWorkflow(
        retrieve_context=retrieve_context,
        generate_response=generate_response,
    )

    with pytest.raises(AIExecutionError):
        asyncio.run(workflow.run(question))

    retrieve_context.assert_awaited_once_with()

    generate_response.assert_awaited_once_with(
        question,
        engineering_context,
    )

    validate_evidence.assert_not_called()


def test_workflow_accepts_insufficient_context(
    question: EngineeringQuestion,
) -> None:
    """Allow responses without unsupported factual findings."""

    context = EngineeringContext(
        context="",
        evidence_ids=frozenset(),
    )

    response = EngineeringAIResponse(
        summary="Insufficient engineering information.",
        findings=[],
        risks=[],
        recommendations=[],
        limitations=[
            "No authorized engineering records were available.",
        ],
    )

    workflow = EngineeringWorkflow(
        retrieve_context=AsyncMock(
            return_value=context,
        ),
        generate_response=AsyncMock(
            return_value=response,
        ),
    )

    result = asyncio.run(workflow.run(question))

    assert result == response

    assert result.findings == []

    assert result.risks == []


def test_concurrent_workflows_keep_state_separate() -> None:
    """Prevent accidental sharing of state across graph invocations."""

    first_question = EngineeringQuestion(
        question="Analyze Project A.",
    )

    second_question = EngineeringQuestion(
        question="Analyze Project B.",
    )

    first_context = EngineeringContext(
        context="Project A engineering records.",
        evidence_ids=frozenset({"project-a"}),
    )

    second_context = EngineeringContext(
        context="Project B engineering records.",
        evidence_ids=frozenset({"project-b"}),
    )

    async def generate_response(
        question: EngineeringQuestion,
        context: EngineeringContext,
    ) -> EngineeringAIResponse:
        await asyncio.sleep(0)

        return EngineeringAIResponse(
            summary=question.question,
            findings=[
                EngineeringFinding(
                    description=context.context,
                    evidence_ids=sorted(context.evidence_ids),
                ),
            ],
            risks=[],
            recommendations=[],
            limitations=[],
        )

    first_workflow = EngineeringWorkflow(
        retrieve_context=AsyncMock(
            return_value=first_context,
        ),
        generate_response=generate_response,
    )

    second_workflow = EngineeringWorkflow(
        retrieve_context=AsyncMock(
            return_value=second_context,
        ),
        generate_response=generate_response,
    )

    async def run_workflows() -> tuple[
        EngineeringAIResponse,
        EngineeringAIResponse,
    ]:
        first_result, second_result = await asyncio.gather(
            first_workflow.run(first_question),
            second_workflow.run(second_question),
        )

        return first_result, second_result

    first_result, second_result = asyncio.run(run_workflows())

    assert first_result.summary == first_question.question

    assert second_result.summary == second_question.question

    assert first_result.findings[0].evidence_ids == [
        "project-a",
    ]

    assert second_result.findings[0].evidence_ids == [
        "project-b",
    ]
