import asyncio
from unittest.mock import AsyncMock

import pytest

from app.ai.conversations.repository import PostgresConversationStore
from app.ai.conversations.retention import purge_expired_conversations
from app.shared.constants import (
    AI_CONVERSATION_PURGE_BATCH_SIZE,
    AI_CONVERSATION_PURGE_MAX_BATCHES,
)


@pytest.mark.parametrize(
    ("batch_results", "expected_total", "expected_calls"),
    [
        (
            [0],
            0,
            1,
        ),
        (
            [AI_CONVERSATION_PURGE_BATCH_SIZE, 5],
            AI_CONVERSATION_PURGE_BATCH_SIZE + 5,
            2,
        ),
        (
            [AI_CONVERSATION_PURGE_BATCH_SIZE] * AI_CONVERSATION_PURGE_MAX_BATCHES,
            AI_CONVERSATION_PURGE_BATCH_SIZE * AI_CONVERSATION_PURGE_MAX_BATCHES,
            AI_CONVERSATION_PURGE_MAX_BATCHES,
        ),
    ],
)
def test_conversation_retention_batches(
    batch_results: list[int],
    expected_total: int,
    expected_calls: int,
) -> None:
    store = AsyncMock(spec=PostgresConversationStore)

    store.purge_expired.side_effect = batch_results

    result = asyncio.run(
        purge_expired_conversations(store),
    )

    assert result == expected_total

    assert store.purge_expired.await_count == expected_calls
