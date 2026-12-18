from typing import NotRequired, TypedDict

from app.ai.schemas import (
    EngineeringAIResponse,
    EngineeringQuestion,
)
from app.ai.tools.engineering import EngineeringContext


class EngineeringWorkflowState(TypedDict):
    """Represent the state of one engineering analysis workflow."""

    question: EngineeringQuestion

    context: NotRequired[EngineeringContext]

    response: NotRequired[EngineeringAIResponse]

    evidence_valid: NotRequired[bool]
