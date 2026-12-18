from enum import StrEnum


class WorkflowNode(StrEnum):
    """Represent engineering workflow node identifiers."""

    RETRIEVE_CONTEXT = "retrieve_context"
    GENERATE_RESPONSE = "generate_response"
    VALIDATE_EVIDENCE = "validate_evidence"
    REJECT_RESPONSE = "reject_response"


class EvidenceValidationRoute(StrEnum):
    """Represent possible evidence validation routes."""

    ACCEPT = "accept"
    REJECT = "reject"
