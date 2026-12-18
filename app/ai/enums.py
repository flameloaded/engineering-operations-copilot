from enum import StrEnum


class RiskSeverity(StrEnum):
    """Represent the severity of an identified engineering risk."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"
    UNKNOWN = "unknown"
