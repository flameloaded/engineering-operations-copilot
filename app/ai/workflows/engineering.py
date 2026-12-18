from collections.abc import Awaitable, Callable

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context

from app.ai.exceptions import (
    AIInvalidEvidenceError,
    AIResponseValidationError,
)
from app.ai.schemas import (
    EngineeringAIResponse,
    EngineeringQuestion,
)
from app.ai.tools.engineering import EngineeringContext
from app.ai.validators import validate_response_evidence
from app.ai.workflows.enums import (
    EvidenceValidationRoute,
    WorkflowNode,
)
from app.ai.workflows.state import EngineeringWorkflowState


class EngineeringWorkflow:
    """Coordinate authorized engineering analysis through LangGraph."""

    def __init__(
        self,
        retrieve_context: Callable[
            [],
            Awaitable[EngineeringContext],
        ],
        generate_response: Callable[
            [EngineeringQuestion, EngineeringContext],
            Awaitable[EngineeringAIResponse],
        ],
    ) -> None:
        self._retrieve_context = retrieve_context
        self._generate_response = generate_response

    async def _retrieve_context_node(
        self,
        state: EngineeringWorkflowState,
    ) -> dict[str, EngineeringContext]:
        """Retrieve authorized engineering context."""

        context = await self._retrieve_context()

        return {"context": context}

    async def _generate_response_node(
        self,
        state: EngineeringWorkflowState,
    ) -> dict[str, EngineeringAIResponse]:
        """Generate a structured engineering response."""

        response = await self._generate_response(
            state["question"],
            state["context"],
        )

        return {"response": response}

    def _validate_evidence_node(
        self,
        state: EngineeringWorkflowState,
    ) -> dict[str, bool]:
        """Determine whether all evidence references are authorized."""

        try:
            validate_response_evidence(
                response=state["response"],
                allowed_evidence_ids=(state["context"].evidence_ids),
            )
        except AIInvalidEvidenceError:
            return {"evidence_valid": False}

        return {"evidence_valid": True}

    def _route_after_validation(
        self,
        state: EngineeringWorkflowState,
    ) -> str:
        """Select the next workflow operation."""

        if state["evidence_valid"]:
            return EvidenceValidationRoute.ACCEPT.value

        return EvidenceValidationRoute.REJECT.value

    def _reject_response_node(
        self,
        state: EngineeringWorkflowState,
    ) -> dict[str, bool]:
        """Terminate execution when evidence validation fails."""

        raise AIInvalidEvidenceError()

    async def run(
        self,
        question: EngineeringQuestion,
    ) -> EngineeringAIResponse:
        """Execute a single engineering analysis workflow."""

        builder = StateGraph(EngineeringWorkflowState)

        builder.add_node(
            WorkflowNode.RETRIEVE_CONTEXT.value,
            self._retrieve_context_node,
        )

        builder.add_node(
            WorkflowNode.GENERATE_RESPONSE.value,
            self._generate_response_node,
        )

        builder.add_node(
            WorkflowNode.VALIDATE_EVIDENCE.value,
            self._validate_evidence_node,
        )

        builder.add_node(
            WorkflowNode.REJECT_RESPONSE.value,
            self._reject_response_node,
        )

        builder.add_edge(
            START,
            WorkflowNode.RETRIEVE_CONTEXT.value,
        )

        builder.add_edge(
            WorkflowNode.RETRIEVE_CONTEXT.value,
            WorkflowNode.GENERATE_RESPONSE.value,
        )

        builder.add_edge(
            WorkflowNode.GENERATE_RESPONSE.value,
            WorkflowNode.VALIDATE_EVIDENCE.value,
        )

        builder.add_conditional_edges(
            WorkflowNode.VALIDATE_EVIDENCE.value,
            self._route_after_validation,
            {
                EvidenceValidationRoute.ACCEPT.value: END,
                EvidenceValidationRoute.REJECT.value: (
                    WorkflowNode.REJECT_RESPONSE.value
                ),
            },
        )

        builder.add_edge(
            WorkflowNode.REJECT_RESPONSE.value,
            END,
        )

        graph = builder.compile()

        with tracing_context(enabled=False):
            result = await graph.ainvoke({"question": question})

        if result.get("evidence_valid") is not True:
            raise AIInvalidEvidenceError()

        response = result.get("response")

        if not isinstance(response, EngineeringAIResponse):
            raise AIResponseValidationError()

        return response
