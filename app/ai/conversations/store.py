from dataclasses import dataclass, replace
from uuid import UUID, uuid4

from app.ai.exceptions import (
    AIConversationCapacityError,
    AIConversationConflictError,
)
from app.ai.schemas import EngineeringQuestion
from app.core.exceptions import NotFoundError
from app.shared.constants import (
    AI_CONVERSATION_MAX_QUESTIONS,
    AI_CONVERSATION_MAX_THREADS,
)


@dataclass(frozen=True, slots=True)
class ConversationHistory:
    """Represent an immutable conversation snapshot."""

    conversation_id: UUID
    owner_id: UUID
    project_id: UUID
    questions: tuple[str, ...]
    revision: int


class ConversationStore:
    """Maintain bounded, process-local conversation memory."""

    def __init__(
        self,
        *,
        max_questions: int = AI_CONVERSATION_MAX_QUESTIONS,
        max_conversations: int = AI_CONVERSATION_MAX_THREADS,
    ) -> None:
        if max_questions < 1 or max_conversations < 1:
            raise ValueError("Conversation limits must be positive.")

        self._max_questions = max_questions
        self._max_conversations = max_conversations

        self._histories: dict[UUID, ConversationHistory] = {}

    def __len__(self) -> int:
        """Return the number of stored conversations."""

        return len(self._histories)

    def _require_capacity(self) -> None:
        """Prevent unbounded conversation creation."""

        if len(self._histories) >= self._max_conversations:
            raise AIConversationCapacityError()

    def prepare(
        self,
        owner_id: UUID,
        project_id: UUID,
        conversation_id: UUID | None = None,
    ) -> ConversationHistory:
        """Prepare a new or existing owned conversation."""

        if conversation_id is None:
            self._require_capacity()

            return ConversationHistory(
                conversation_id=uuid4(),
                owner_id=owner_id,
                project_id=project_id,
                questions=(),
                revision=0,
            )

        history = self._histories.get(conversation_id)

        if (
            history is None
            or history.owner_id != owner_id
            or history.project_id != project_id
        ):
            raise NotFoundError()

        return history

    def append(
        self,
        history: ConversationHistory,
        question: EngineeringQuestion,
    ) -> ConversationHistory:
        """Save a successful turn without overwriting newer history."""

        current = self._histories.get(history.conversation_id)

        if history.revision == 0:
            if current is not None:
                raise AIConversationConflictError()

            self._require_capacity()

        elif current != history:
            raise AIConversationConflictError()

        questions = (
            *history.questions,
            question.question,
        )

        updated = replace(
            history,
            questions=questions[-self._max_questions :],
            revision=history.revision + 1,
        )

        self._histories[history.conversation_id] = updated

        return updated
