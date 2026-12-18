from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.ai.conversations import rate_limit
from app.ai.conversations.rate_limit import AIGenerationLimiter
from app.shared.constants import (
    AI_GENERATION_MAX_REQUESTS,
    AI_GENERATION_WINDOW_SECONDS,
)


def test_generation_request_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject attempts beyond the configured window limit."""

    clock = Mock(return_value=100.0)

    monkeypatch.setattr(rate_limit, "monotonic", clock)

    limiter = AIGenerationLimiter()
    user_id = uuid4()

    for _ in range(AI_GENERATION_MAX_REQUESTS):
        with limiter.acquire(user_id):
            pass

    with pytest.raises(HTTPException) as error, limiter.acquire(user_id):
        pass

    assert error.value.status_code == 429
    assert error.value.headers is not None

    assert error.value.headers["Retry-After"] == str(
        AI_GENERATION_WINDOW_SECONDS,
    )

    clock.return_value = 100.0 + AI_GENERATION_WINDOW_SECONDS

    with limiter.acquire(user_id):
        pass


def test_concurrent_generation_rejected() -> None:
    """Prevent simultaneous generation for the same user."""

    limiter = AIGenerationLimiter()
    user_id = uuid4()

    with limiter.acquire(user_id):
        with pytest.raises(HTTPException) as error, limiter.acquire(user_id):
            pass

        assert error.value.status_code == 429

    with limiter.acquire(user_id):
        pass


def test_failed_generation_releases_reservation() -> None:
    """Release the active reservation but count failed attempts."""

    limiter = AIGenerationLimiter()
    user_id = uuid4()

    with pytest.raises(RuntimeError), limiter.acquire(user_id):
        raise RuntimeError("Simulated provider failure.")

    for _ in range(AI_GENERATION_MAX_REQUESTS - 1):
        with limiter.acquire(user_id):
            pass

    with pytest.raises(HTTPException) as error, limiter.acquire(user_id):
        pass

    assert error.value.status_code == 429


def test_independent_users() -> None:
    """Keep generation limits independent between users."""

    limiter = AIGenerationLimiter()

    first_user = uuid4()
    second_user = uuid4()

    with limiter.acquire(first_user), limiter.acquire(second_user):
        pass


def test_generation_capacity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Bound memory usage and reclaim expired user records."""

    clock = Mock(return_value=100.0)

    monkeypatch.setattr(rate_limit, "monotonic", clock)

    monkeypatch.setattr(
        rate_limit,
        "AI_GENERATION_MAX_TRACKED_USERS",
        1,
    )

    limiter = AIGenerationLimiter()

    first_user = uuid4()
    second_user = uuid4()

    with limiter.acquire(first_user):
        pass

    with pytest.raises(HTTPException) as error, limiter.acquire(second_user):
        pass

    assert error.value.status_code == 429

    clock.return_value = 100.0 + AI_GENERATION_WINDOW_SECONDS

    with limiter.acquire(second_user):
        pass
