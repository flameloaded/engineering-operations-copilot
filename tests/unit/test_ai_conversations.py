from uuid import uuid4

import pytest

from app.ai.conversations.store import ConversationStore
from app.ai.exceptions import (
    AIConversationCapacityError,
    AIConversationConflictError,
)
from app.ai.schemas import EngineeringQuestion
from app.core.exceptions import NotFoundError


def test_new_conversation_saved_after_success() -> None:
    """Prepare a conversation without immediately storing it."""

    store = ConversationStore()

    owner_id = uuid4()
    project_id = uuid4()

    history = store.prepare(
        owner_id=owner_id,
        project_id=project_id,
    )

    assert len(store) == 0
    assert history.revision == 0
    assert history.questions == ()

    updated = store.append(
        history=history,
        question=EngineeringQuestion(
            question="What is the project status?",
        ),
    )

    assert len(store) == 1
    assert updated.revision == 1

    assert updated.conversation_id == history.conversation_id

    assert updated.questions == ("What is the project status?",)

    assert history.questions == ()

    loaded = store.prepare(
        owner_id=owner_id,
        project_id=project_id,
        conversation_id=updated.conversation_id,
    )

    assert loaded == updated


def test_history_retains_latest_questions() -> None:
    """Remove old questions when the memory limit is exceeded."""

    store = ConversationStore(max_questions=2)

    history = store.prepare(
        owner_id=uuid4(),
        project_id=uuid4(),
    )

    for number in range(1, 4):
        history = store.append(
            history=history,
            question=EngineeringQuestion(
                question=f"Question {number}",
            ),
        )

    assert history.questions == (
        "Question 2",
        "Question 3",
    )

    assert history.revision == 3


@pytest.mark.parametrize(
    "case",
    [
        "wrong_owner",
        "wrong_project",
        "unknown_conversation",
    ],
)
def test_inaccessible_conversation(
    case: str,
) -> None:
    """Prevent missing or incorrectly scoped history access."""

    store = ConversationStore()

    owner_id = uuid4()
    project_id = uuid4()

    history = store.prepare(
        owner_id=owner_id,
        project_id=project_id,
    )

    saved = store.append(
        history=history,
        question=EngineeringQuestion(
            question="Analyze the project.",
        ),
    )

    conversation_id = saved.conversation_id

    if case == "wrong_owner":
        owner_id = uuid4()

    elif case == "wrong_project":
        project_id = uuid4()

    else:
        conversation_id = uuid4()

    with pytest.raises(NotFoundError):
        store.prepare(
            owner_id=owner_id,
            project_id=project_id,
            conversation_id=conversation_id,
        )


def test_conversation_capacity() -> None:
    """Prevent new conversations beyond the configured capacity."""

    store = ConversationStore(
        max_conversations=1,
    )

    owner_id = uuid4()
    project_id = uuid4()

    history = store.prepare(
        owner_id=owner_id,
        project_id=project_id,
    )

    saved = store.append(
        history=history,
        question=EngineeringQuestion(
            question="Summarize the project.",
        ),
    )

    with pytest.raises(AIConversationCapacityError):
        store.prepare(
            owner_id=uuid4(),
            project_id=uuid4(),
        )

    existing = store.prepare(
        owner_id=owner_id,
        project_id=project_id,
        conversation_id=saved.conversation_id,
    )

    assert existing == saved


def test_stale_conversation_update_rejected() -> None:
    """Prevent an old revision from overwriting newer history."""

    store = ConversationStore()

    initial = store.prepare(
        owner_id=uuid4(),
        project_id=uuid4(),
    )

    first = store.append(
        history=initial,
        question=EngineeringQuestion(
            question="Question 1",
        ),
    )

    second = store.append(
        history=first,
        question=EngineeringQuestion(
            question="Question 2",
        ),
    )

    with pytest.raises(AIConversationConflictError) as error:
        store.append(
            history=first,
            question=EngineeringQuestion(
                question="Conflicting question",
            ),
        )

    assert error.value.status_code == 409

    current = store.prepare(
        owner_id=second.owner_id,
        project_id=second.project_id,
        conversation_id=second.conversation_id,
    )

    assert current.questions == (
        "Question 1",
        "Question 2",
    )

    assert current.revision == 2


@pytest.mark.parametrize(
    ("max_questions", "max_conversations"),
    [
        (0, 1),
        (1, 0),
    ],
)
def test_invalid_conversation_limits(
    max_questions: int,
    max_conversations: int,
) -> None:
    """Reject invalid conversation capacity configuration."""

    with pytest.raises(ValueError):
        ConversationStore(
            max_questions=max_questions,
            max_conversations=max_conversations,
        )
