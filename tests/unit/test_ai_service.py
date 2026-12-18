import asyncio
import json
import os
from dataclasses import dataclass
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from langchain_core.exceptions import OutputParserException
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from openai import OpenAIError
from pydantic import SecretStr, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.config import AISettings
from app.ai.conversations.store import ConversationStore
from app.ai.enums import RiskSeverity
from app.ai.exceptions import (
    AIConfigurationError,
    AIDisabledError,
    AIExecutionError,
    AIInvalidEvidenceError,
    AIResponseValidationError,
)
from app.ai.schemas import (
    EngineeringAIResponse,
    EngineeringFinding,
    EngineeringQuestion,
    EngineeringRisk,
)
from app.ai.service import EngineeringCopilotService
from app.ai.tools.engineering import EngineeringContext
from app.core.exceptions import ForbiddenError, NotFoundError
from app.modules.permissions.policy import Principal
from app.shared.constants import (
    AI_CONFIGURATION_ERROR_CODE,
    AI_EXECUTION_ERROR_CODE,
    AI_INVALID_EVIDENCE_ERROR_CODE,
    AI_INVALID_RESPONSE_ERROR_CODE,
    AI_PROJECT_SNAPSHOT_EVIDENCE_PREFIX,
)


@dataclass
class ServiceHarness:
    """Hold isolated dependencies for service tests."""

    service: EngineeringCopilotService
    session: MagicMock
    settings: AISettings
    actor: Principal
    project_id: UUID
    question: EngineeringQuestion
    context: EngineeringContext
    data_tools: MagicMock
    model_factory: MagicMock
    invoke: AsyncMock
    response: EngineeringAIResponse


@pytest.fixture
def harness(
    monkeypatch: pytest.MonkeyPatch,
) -> ServiceHarness:
    """Prepare the service without database or API requests."""

    for name in tuple(os.environ):
        if name.upper().startswith("ENGOPS_AI_"):
            monkeypatch.delenv(name, raising=False)

    settings = AISettings(
        _env_file=None,
        enabled=True,
        model_name="test-model",
        api_key=SecretStr("fake-test-key"),
    )

    session = MagicMock(spec=AsyncSession)

    actor = Principal(
        user_id=uuid4(),
        memberships=frozenset(),
        grants=frozenset(),
    )

    project_id = uuid4()

    question = EngineeringQuestion(
        question="What is the project completion rate?",
    )

    evidence_id = f"{AI_PROJECT_SNAPSHOT_EVIDENCE_PREFIX}:{project_id}"

    context = EngineeringContext(
        context=json.dumps(
            {
                "scope": "project",
                "evidence_id": evidence_id,
                "data": {
                    "total_tasks": 20,
                    "completed_tasks": 15,
                    "blocked_tasks": 2,
                    "completion_percent": 75.0,
                },
            }
        ),
        evidence_ids=frozenset({evidence_id}),
    )

    response = EngineeringAIResponse(
        summary="The project is 75% complete.",
        findings=[
            EngineeringFinding(
                description="15 of 20 tasks are completed.",
                evidence_ids=[evidence_id],
            )
        ],
        risks=[
            EngineeringRisk(
                description="Two tasks are blocked.",
                severity=RiskSeverity.UNKNOWN,
                evidence_ids=[evidence_id],
            )
        ],
        recommendations=[
            "Review the blocked tasks.",
        ],
        limitations=[
            "Individual task details are unavailable.",
        ],
    )

    data_tools = MagicMock()

    data_tools.return_value.get_project_context = AsyncMock(
        return_value=context,
    )

    monkeypatch.setattr(
        "app.ai.service.EngineeringDataTools",
        data_tools,
    )

    invoke = AsyncMock(
        return_value={
            "raw": None,
            "parsed": response,
            "parsing_error": None,
        }
    )

    model = MagicMock(spec=BaseChatModel)

    structured_model = MagicMock()

    structured_model.ainvoke = invoke

    model.with_structured_output.return_value = structured_model

    model_factory = MagicMock(
        return_value=model,
    )

    monkeypatch.setattr(
        "app.ai.service.create_chat_model",
        model_factory,
    )

    service = EngineeringCopilotService(
        session=session,
        settings=settings,
    )

    return ServiceHarness(
        service=service,
        session=session,
        settings=settings,
        actor=actor,
        project_id=project_id,
        question=question,
        context=context,
        data_tools=data_tools,
        model_factory=model_factory,
        invoke=invoke,
        response=response,
    )


def analyze(
    harness: ServiceHarness,
) -> EngineeringAIResponse:
    """Execute the configured analysis workflow."""

    return asyncio.run(
        harness.service.analyze_project(
            actor=harness.actor,
            project_id=harness.project_id,
            question=harness.question,
        )
    )


def test_successful_project_analysis(
    harness: ServiceHarness,
) -> None:
    """Verify successful authorized structured analysis."""

    result = analyze(harness)

    assert isinstance(result, EngineeringAIResponse)
    assert result == harness.response

    harness.data_tools.assert_called_once_with(
        session=harness.session,
        actor=harness.actor,
        project_id=harness.project_id,
    )

    (harness.data_tools.return_value.get_project_context.assert_awaited_once_with())

    harness.model_factory.assert_called_once_with(
        harness.settings,
    )

    model = harness.model_factory.return_value

    model.with_structured_output.assert_called_once_with(
        EngineeringAIResponse,
        method="function_calling",
        strict=False,
        include_raw=True,
    )

    harness.invoke.assert_awaited_once()

    messages = harness.invoke.await_args.args[0]

    assert len(messages) == 2

    assert isinstance(messages[0], SystemMessage)
    assert isinstance(messages[1], HumanMessage)

    assert harness.context.context in messages[1].content
    assert harness.question.question in messages[1].content


def test_disabled_ai_stops_execution(
    harness: ServiceHarness,
) -> None:
    """Reject disabled AI before retrieving project data."""

    harness.service = EngineeringCopilotService(
        session=harness.session,
        settings=harness.settings.model_copy(update={"enabled": False}),
    )

    with pytest.raises(AIDisabledError):
        analyze(harness)

    harness.data_tools.assert_not_called()
    harness.model_factory.assert_not_called()
    harness.invoke.assert_not_awaited()


@pytest.mark.parametrize(
    "error_type",
    [
        ForbiddenError,
        NotFoundError,
    ],
)
def test_context_access_errors_stop_execution(
    harness: ServiceHarness,
    error_type: type[Exception],
) -> None:
    """Preserve access errors and prevent model execution."""

    (harness.data_tools.return_value.get_project_context.side_effect) = error_type()

    with pytest.raises(error_type):
        analyze(harness)

    harness.model_factory.assert_not_called()
    harness.invoke.assert_not_awaited()


@pytest.mark.parametrize(
    "case",
    [
        "not_dictionary",
        "missing_parsed",
        "parsing_error",
        "wrong_parsed_type",
    ],
)
def test_invalid_model_response(
    harness: ServiceHarness,
    case: str,
) -> None:
    """Reject unusable model response envelopes."""

    if case == "not_dictionary":
        harness.invoke.return_value = None

    elif case == "missing_parsed":
        harness.invoke.return_value = {
            "raw": None,
            "parsed": None,
            "parsing_error": None,
        }

    elif case == "parsing_error":
        harness.invoke.return_value = {
            "raw": None,
            "parsed": harness.response,
            "parsing_error": ValueError("Invalid model output."),
        }

    else:
        harness.invoke.return_value = {
            "raw": None,
            "parsed": {"summary": "Invalid response object."},
            "parsing_error": None,
        }

    with pytest.raises(AIResponseValidationError) as error:
        analyze(harness)

    assert error.value.status_code == 502

    assert error.value.code == AI_INVALID_RESPONSE_ERROR_CODE


@pytest.mark.parametrize(
    "field",
    [
        "findings",
        "risks",
    ],
)
def test_unknown_evidence_rejected(
    harness: ServiceHarness,
    field: str,
) -> None:
    """Reject unsupported evidence identifiers."""

    if field == "findings":
        harness.response.findings[0].evidence_ids.append("unknown-evidence")

    else:
        harness.response.risks[0].evidence_ids.append("unknown-evidence")

    with pytest.raises(AIInvalidEvidenceError) as error:
        analyze(harness)

    assert error.value.status_code == 502

    assert error.value.code == AI_INVALID_EVIDENCE_ERROR_CODE


@pytest.mark.parametrize(
    "provider_error",
    [
        TimeoutError("Private upstream timeout details."),
        OpenAIError("Private provider error details."),
    ],
)
def test_provider_execution_failure(
    harness: ServiceHarness,
    provider_error: Exception,
) -> None:
    """Translate provider failures into safe application errors."""

    harness.invoke.side_effect = provider_error

    with pytest.raises(AIExecutionError) as error:
        analyze(harness)

    assert error.value.status_code == 503

    assert error.value.code == AI_EXECUTION_ERROR_CODE

    assert str(provider_error) not in str(error.value)


def test_output_parser_failure(
    harness: ServiceHarness,
) -> None:
    """Handle model parsing failures."""

    harness.invoke.side_effect = OutputParserException(
        "Invalid structured model response."
    )

    with pytest.raises(AIResponseValidationError):
        analyze(harness)


def test_service_loads_default_settings(
    harness: ServiceHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Load cached settings when configuration is not injected."""

    get_settings = MagicMock(
        return_value=harness.settings,
    )

    monkeypatch.setattr(
        "app.ai.service.get_ai_settings",
        get_settings,
    )

    harness.service = EngineeringCopilotService(
        session=harness.session,
    )

    result = analyze(harness)

    assert result == harness.response

    get_settings.assert_called_once_with()


def test_empty_findings_and_risks(
    harness: ServiceHarness,
) -> None:
    """Permit responses with insufficient evidence."""

    response = EngineeringAIResponse(
        summary="Insufficient engineering information.",
        findings=[],
        risks=[],
        recommendations=[],
        limitations=[
            "More engineering information is required.",
        ],
    )

    harness.invoke.return_value = {
        "raw": None,
        "parsed": response,
        "parsing_error": None,
    }

    result = analyze(harness)

    assert result.findings == []
    assert result.risks == []

    assert result == response


def test_revalidation_rejects_invalid_parsed_model(
    harness: ServiceHarness,
) -> None:
    """Reject invalid data after initial model parsing."""

    harness.response.findings[0].evidence_ids.clear()

    with pytest.raises(AIResponseValidationError):
        analyze(harness)


def test_invalid_ai_configuration(
    harness: ServiceHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject invalid configuration before retrieving data."""

    with pytest.raises(ValidationError) as validation_error:
        AISettings(
            _env_file=None,
            enabled=True,
            api_key=None,
        )

    get_settings = MagicMock(
        side_effect=validation_error.value,
    )

    monkeypatch.setattr(
        "app.ai.service.get_ai_settings",
        get_settings,
    )

    harness.service = EngineeringCopilotService(
        session=harness.session,
    )

    with pytest.raises(AIConfigurationError) as error:
        analyze(harness)

    assert error.value.status_code == 503

    assert error.value.code == AI_CONFIGURATION_ERROR_CODE

    harness.data_tools.assert_not_called()
    harness.model_factory.assert_not_called()
    harness.invoke.assert_not_awaited()


def test_model_validation_failure(
    harness: ServiceHarness,
) -> None:
    """Translate Pydantic model validation failures."""

    with pytest.raises(ValidationError) as validation_error:
        EngineeringAIResponse.model_validate({})

    harness.invoke.side_effect = validation_error.value

    with pytest.raises(AIResponseValidationError) as error:
        analyze(harness)

    assert error.value.status_code == 502

    assert error.value.code == AI_INVALID_RESPONSE_ERROR_CODE


def test_conversation_follow_up(
    harness: ServiceHarness,
) -> None:
    """Use previous questions with fresh authorized context."""

    store = ConversationStore()

    first = asyncio.run(
        harness.service.analyze_conversation(
            actor=harness.actor,
            project_id=harness.project_id,
            question=harness.question,
            store=store,
        )
    )

    first_messages = harness.invoke.await_args.args[0]

    assert len(first_messages) == 2

    follow_up = EngineeringQuestion(
        question="What about the remaining tasks?",
    )

    fresh_context = EngineeringContext(
        context="Updated project metrics: 16 completed tasks.",
        evidence_ids=harness.context.evidence_ids,
    )

    harness.data_tools.return_value.get_project_context.return_value = fresh_context

    second = asyncio.run(
        harness.service.analyze_conversation(
            actor=harness.actor,
            project_id=harness.project_id,
            question=follow_up,
            store=store,
            conversation_id=first.conversation_id,
        )
    )

    assert second.conversation_id == first.conversation_id
    assert second.response == harness.response

    messages = harness.invoke.await_args.args[0]

    assert len(messages) == 3

    assert isinstance(messages[0], SystemMessage)
    assert isinstance(messages[1], HumanMessage)
    assert isinstance(messages[2], HumanMessage)

    assert harness.question.question in messages[1].content

    assert harness.context.context not in messages[1].content

    assert harness.response.summary not in messages[1].content

    assert fresh_context.context in messages[2].content

    assert follow_up.question in messages[2].content

    assert harness.data_tools.return_value.get_project_context.await_count == 2

    history = store.prepare(
        owner_id=harness.actor.user_id,
        project_id=harness.project_id,
        conversation_id=first.conversation_id,
    )

    assert history.questions == (
        harness.question.question,
        follow_up.question,
    )

    assert history.revision == 2


def test_revoked_project_access_blocks_history(
    harness: ServiceHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Revalidate project permissions before loading history."""

    store = ConversationStore()

    first = asyncio.run(
        harness.service.analyze_conversation(
            actor=harness.actor,
            project_id=harness.project_id,
            question=harness.question,
            store=store,
        )
    )

    prepare = MagicMock(wraps=store.prepare)

    monkeypatch.setattr(
        store,
        "prepare",
        prepare,
    )

    harness.invoke.reset_mock()
    harness.model_factory.reset_mock()

    harness.data_tools.return_value.get_project_context.side_effect = ForbiddenError()

    with pytest.raises(ForbiddenError):
        asyncio.run(
            harness.service.analyze_conversation(
                actor=harness.actor,
                project_id=harness.project_id,
                question=EngineeringQuestion(
                    question="What about the blocked tasks?",
                ),
                store=store,
                conversation_id=first.conversation_id,
            )
        )

    prepare.assert_not_called()
    harness.model_factory.assert_not_called()
    harness.invoke.assert_not_awaited()


def test_foreign_conversation_rejected(
    harness: ServiceHarness,
) -> None:
    """Prevent access to another user's conversation."""

    store = ConversationStore()

    foreign_history = store.prepare(
        owner_id=uuid4(),
        project_id=harness.project_id,
    )

    saved = store.append(
        history=foreign_history,
        question=EngineeringQuestion(
            question="Another user's private question.",
        ),
    )

    with pytest.raises(NotFoundError):
        asyncio.run(
            harness.service.analyze_conversation(
                actor=harness.actor,
                project_id=harness.project_id,
                question=harness.question,
                store=store,
                conversation_id=saved.conversation_id,
            )
        )

    harness.model_factory.assert_not_called()
    harness.invoke.assert_not_awaited()


@pytest.mark.parametrize(
    "existing_conversation",
    [
        False,
        True,
    ],
)
def test_failed_model_request_preserves_history(
    harness: ServiceHarness,
    existing_conversation: bool,
) -> None:
    """Prevent failed AI requests from changing history."""

    store = ConversationStore()

    conversation_id = None

    if existing_conversation:
        first = asyncio.run(
            harness.service.analyze_conversation(
                actor=harness.actor,
                project_id=harness.project_id,
                question=harness.question,
                store=store,
            )
        )

        conversation_id = first.conversation_id

    harness.invoke.side_effect = TimeoutError("Simulated provider timeout.")

    with pytest.raises(AIExecutionError):
        asyncio.run(
            harness.service.analyze_conversation(
                actor=harness.actor,
                project_id=harness.project_id,
                question=EngineeringQuestion(
                    question="Analyze the remaining tasks.",
                ),
                store=store,
                conversation_id=conversation_id,
            )
        )

    if conversation_id is None:
        assert len(store) == 0

    else:
        history = store.prepare(
            owner_id=harness.actor.user_id,
            project_id=harness.project_id,
            conversation_id=conversation_id,
        )

        assert history.revision == 1

        assert history.questions == (harness.question.question,)


def test_invalid_evidence_does_not_save_conversation(
    harness: ServiceHarness,
) -> None:
    """Save history only after evidence validation passes."""

    store = ConversationStore()

    harness.response.findings[0].evidence_ids.append("unsupported-evidence")

    with pytest.raises(AIInvalidEvidenceError):
        asyncio.run(
            harness.service.analyze_conversation(
                actor=harness.actor,
                project_id=harness.project_id,
                question=harness.question,
                store=store,
            )
        )

    assert len(store) == 0
