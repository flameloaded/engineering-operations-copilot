from app.ai.exceptions import AIInvalidEvidenceError
from app.ai.schemas import EngineeringAIResponse


def validate_response_evidence(
    response: EngineeringAIResponse,
    allowed_evidence_ids: frozenset[str],
) -> None:
    """Reject response evidence not supplied in authorized context."""

    referenced_evidence_ids: set[str] = set()

    for finding in response.findings:
        referenced_evidence_ids.update(finding.evidence_ids)

    for risk in response.risks:
        referenced_evidence_ids.update(risk.evidence_ids)

    unknown_evidence_ids = referenced_evidence_ids - allowed_evidence_ids

    if unknown_evidence_ids:
        raise AIInvalidEvidenceError()
