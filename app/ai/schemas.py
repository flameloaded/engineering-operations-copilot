from typing import Annotated
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
)

from app.ai.enums import RiskSeverity
from app.shared.constants import (
    AI_CONTEXT_MAX_LENGTH,
    AI_EVIDENCE_ID_MAX_LENGTH,
    AI_EVIDENCE_MAX_ITEMS,
    AI_QUESTION_MAX_LENGTH,
    AI_RESPONSE_MAX_ITEMS,
    AI_RESPONSE_TEXT_MAX_LENGTH,
    TITLE_MAX_LENGTH,
)

QuestionText = Annotated[
    str,
    StringConstraints(
        strict=True,
        strip_whitespace=True,
        min_length=1,
        max_length=AI_QUESTION_MAX_LENGTH,
    ),
]


ContextText = Annotated[
    str,
    StringConstraints(
        strict=True,
        max_length=AI_CONTEXT_MAX_LENGTH,
    ),
]


ConversationTitle = Annotated[
    str,
    StringConstraints(
        strict=True,
        strip_whitespace=True,
        min_length=1,
        max_length=TITLE_MAX_LENGTH,
    ),
]


ResponseText = Annotated[
    str,
    StringConstraints(
        strict=True,
        strip_whitespace=True,
        min_length=1,
        max_length=AI_RESPONSE_TEXT_MAX_LENGTH,
    ),
]


EvidenceID = Annotated[
    str,
    StringConstraints(
        strict=True,
        strip_whitespace=True,
        min_length=1,
        max_length=AI_EVIDENCE_ID_MAX_LENGTH,
    ),
]


EvidenceReferences = Annotated[
    list[EvidenceID],
    Field(
        min_length=1,
        max_length=AI_EVIDENCE_MAX_ITEMS,
    ),
]


class AISchema(BaseModel):
    """Provide common validation rules for AI schemas."""

    model_config = ConfigDict(
        extra="forbid",
    )


class ConversationRename(AISchema):
    """Validate conversation title updates."""

    title: ConversationTitle


class EngineeringQuestion(AISchema):
    """Represent a user-submitted engineering question."""

    question: QuestionText = Field(
        description="The engineering operations question.",
    )


class EngineeringPromptInput(EngineeringQuestion):
    """Represent internally prepared engineering prompt inputs."""

    context: ContextText = Field(
        description=("Authorized engineering context prepared by the backend."),
    )


class EngineeringFinding(AISchema):
    """Represent an evidence-based engineering finding."""

    description: ResponseText

    evidence_ids: EvidenceReferences = Field(
        description="Identifiers of supporting engineering records.",
    )


class EngineeringRisk(AISchema):
    """Represent an identified engineering risk."""

    description: ResponseText

    severity: RiskSeverity

    evidence_ids: EvidenceReferences = Field(
        description=("Identifiers of records supporting the identified risk."),
    )


class EngineeringAIResponse(AISchema):
    """Represent a structured engineering operations response."""

    summary: ResponseText

    findings: list[EngineeringFinding] = Field(
        max_length=AI_RESPONSE_MAX_ITEMS,
    )

    risks: list[EngineeringRisk] = Field(
        max_length=AI_RESPONSE_MAX_ITEMS,
    )

    recommendations: list[ResponseText] = Field(
        max_length=AI_RESPONSE_MAX_ITEMS,
    )

    limitations: list[ResponseText] = Field(
        max_length=AI_RESPONSE_MAX_ITEMS,
    )


class EngineeringConversationResponse(AISchema):
    """Represent the result of a successful conversation turn."""

    conversation_id: UUID

    response: EngineeringAIResponse
