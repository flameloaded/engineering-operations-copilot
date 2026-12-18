from enum import StrEnum


class MessageRole(StrEnum):
    """Represent supported persistent conversation message roles."""

    USER = "user"
    ASSISTANT = "assistant"
