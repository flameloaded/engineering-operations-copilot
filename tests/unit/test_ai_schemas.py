import pytest
from pydantic import ValidationError

from app.ai.enums import RiskSeverity
from app.ai.schemas import (
    EngineeringAIResponse,
    EngineeringFinding,
    EngineeringPromptInput,
    EngineeringQuestion,
    EngineeringRisk,
)
from app.shared.constants import (
    AI_CONTEXT_MAX_LENGTH,
    AI_EVIDENCE_ID_MAX_LENGTH,
    AI_QUESTION_MAX_LENGTH,
    AI_RESPONSE_MAX_ITEMS,
    AI_RESPONSE_TEXT_MAX_LENGTH,
)


def make_valid_response() -> dict[str, object]:
    """Return a valid example engineering response."""

    return {
        "summary": "The sprint is progressing.",
        "findings": [
            {
                "description": "15 of 20 tasks are completed.",
                "evidence_ids": ["sprint-005"],
            }
        ],
        "risks": [
            {
                "description": "Two tasks are blocked.",
                "severity": RiskSeverity.UNKNOWN.value,
                "evidence_ids": ["task-018", "task-019"],
            }
        ],
        "recommendations": [
            "Review blocked task dependencies.",
        ],
        "limitations": [
            "Sprint deadline information is unavailable.",
        ],
    }


def test_question_normalization() -> None:
    """Remove surrounding whitespace from questions."""

    request = EngineeringQuestion(
        question="   How many tasks are blocked?   ",
    )

    assert request.question == "How many tasks are blocked?"


@pytest.mark.parametrize(
    "question",
    [
        "",
        "   ",
        "a" * (AI_QUESTION_MAX_LENGTH + 1),
        123,
    ],
)
def test_invalid_questions(question: object) -> None:
    """Reject invalid question values."""

    with pytest.raises(ValidationError):
        EngineeringQuestion.model_validate(
            {"question": question},
        )


def test_public_question_rejects_context() -> None:
    """Prevent unexpected context in the public input schema."""

    with pytest.raises(ValidationError) as error:
        EngineeringQuestion.model_validate(
            {
                "question": "Summarize the sprint.",
                "context": "Unverified engineering records.",
            }
        )

    assert error.value.errors()[0]["type"] == "extra_forbidden"


def test_internal_prompt_input() -> None:
    """Accept internally prepared questions and context."""

    prompt_input = EngineeringPromptInput(
        question="Summarize the sprint.",
        context="Sprint contains 20 tasks.",
    )

    assert prompt_input.question == "Summarize the sprint."

    assert prompt_input.context == "Sprint contains 20 tasks."


def test_empty_context_is_supported() -> None:
    """Support questions with insufficient engineering context."""

    prompt_input = EngineeringPromptInput(
        question="Summarize the sprint.",
        context="",
    )

    assert prompt_input.context == ""


def test_context_length_limit() -> None:
    """Reject context exceeding the configured maximum."""

    with pytest.raises(ValidationError):
        EngineeringPromptInput(
            question="Summarize the sprint.",
            context="a" * (AI_CONTEXT_MAX_LENGTH + 1),
        )


def test_valid_structured_response() -> None:
    """Validate a complete nested AI response."""

    response = EngineeringAIResponse.model_validate(
        make_valid_response(),
    )

    assert response.summary == "The sprint is progressing."

    assert len(response.findings) == 1

    assert len(response.risks) == 1

    assert isinstance(
        response.findings[0],
        EngineeringFinding,
    )

    assert isinstance(
        response.risks[0],
        EngineeringRisk,
    )

    assert response.risks[0].severity is RiskSeverity.UNKNOWN

    assert response.findings[0].evidence_ids == [
        "sprint-005",
    ]


def test_empty_response_collections() -> None:
    """Allow insufficient-data responses without invented findings."""

    response = EngineeringAIResponse(
        summary="Insufficient engineering information.",
        findings=[],
        risks=[],
        recommendations=[],
        limitations=["No relevant records were available."],
    )

    assert response.findings == []

    assert response.risks == []

    assert response.recommendations == []

    assert len(response.limitations) == 1


def test_risk_severity_values() -> None:
    """Verify supported risk severity classifications."""

    assert {severity.value for severity in RiskSeverity} == {
        "low",
        "medium",
        "high",
        "critical",
        "unknown",
    }


def test_invalid_risk_severity() -> None:
    """Reject unsupported severity classifications."""

    with pytest.raises(ValidationError):
        EngineeringRisk.model_validate(
            {
                "description": "Sprint delivery risk.",
                "severity": "invalid_severity",
                "evidence_ids": ["sprint-005"],
            }
        )


def test_finding_requires_evidence() -> None:
    """Reject findings without evidence references."""

    with pytest.raises(ValidationError):
        EngineeringFinding(
            description="Tasks are completed.",
            evidence_ids=[],
        )


def test_risk_requires_evidence() -> None:
    """Reject risks without evidence references."""

    with pytest.raises(ValidationError):
        EngineeringRisk(
            description="Deployment is at risk.",
            severity=RiskSeverity.HIGH,
            evidence_ids=[],
        )


def test_evidence_identifier_length() -> None:
    """Reject excessively long evidence identifiers."""

    with pytest.raises(ValidationError):
        EngineeringFinding(
            description="Sprint progress finding.",
            evidence_ids=[
                "a" * (AI_EVIDENCE_ID_MAX_LENGTH + 1),
            ],
        )


@pytest.mark.parametrize(
    "field",
    [
        "summary",
        "findings",
        "risks",
        "recommendations",
        "limitations",
    ],
)
def test_required_response_fields(field: str) -> None:
    """Reject responses missing required fields."""

    payload = make_valid_response()

    payload.pop(field)

    with pytest.raises(ValidationError):
        EngineeringAIResponse.model_validate(payload)


def test_response_rejects_unexpected_fields() -> None:
    """Reject output fields outside the approved schema."""

    payload = make_valid_response()

    payload["unexpected_field"] = "Unexpected content."

    with pytest.raises(ValidationError):
        EngineeringAIResponse.model_validate(payload)


def test_response_collection_limit() -> None:
    """Reject excessive recommendations."""

    payload = make_valid_response()

    payload["recommendations"] = ["Review task dependencies."] * (
        AI_RESPONSE_MAX_ITEMS + 1
    )

    with pytest.raises(ValidationError):
        EngineeringAIResponse.model_validate(payload)


@pytest.mark.parametrize(
    "summary",
    [
        "",
        "   ",
        "a" * (AI_RESPONSE_TEXT_MAX_LENGTH + 1),
    ],
)
def test_invalid_response_summary(summary: str) -> None:
    """Reject invalid or oversized response summaries."""

    payload = make_valid_response()

    payload["summary"] = summary

    with pytest.raises(ValidationError):
        EngineeringAIResponse.model_validate(payload)


def test_response_json_schema() -> None:
    """Verify that the response exposes a structured JSON schema."""

    schema = EngineeringAIResponse.model_json_schema()

    assert schema["type"] == "object"

    assert schema["additionalProperties"] is False

    assert set(schema["required"]) == {
        "summary",
        "findings",
        "risks",
        "recommendations",
        "limitations",
    }

    assert "EngineeringFinding" in schema["$defs"]

    assert "EngineeringRisk" in schema["$defs"]

    assert "RiskSeverity" in schema["$defs"]
