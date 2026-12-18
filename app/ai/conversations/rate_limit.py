from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from math import ceil
from threading import Lock
from time import monotonic
from uuid import UUID

from app.ai.conversations.rate_limit_errors import (
    generation_busy_error,
    generation_limit_error,
    generation_quota_error,
)
from app.shared.constants import (
    AI_GENERATION_MAX_REQUESTS,
    AI_GENERATION_MAX_TRACKED_USERS,
    AI_GENERATION_WINDOW_SECONDS,
)


@dataclass(slots=True)
class _UserGenerationState:
    """Maintain generation attempts for one authenticated user."""

    attempts: deque[float] = field(default_factory=deque)

    in_flight: bool = False


class AIGenerationLimiter:
    """Enforce bounded, process-local AI generation limits."""

    def __init__(self) -> None:
        self._users: dict[UUID, _UserGenerationState] = {}

        self._lock = Lock()

    @staticmethod
    def _prune(
        state: _UserGenerationState,
        now: float,
    ) -> None:
        """Remove attempts outside the rolling time window."""

        while (
            state.attempts and now - state.attempts[0] >= AI_GENERATION_WINDOW_SECONDS
        ):
            state.attempts.popleft()

    def _remove_idle_users(
        self,
        now: float,
    ) -> None:
        """Reclaim memory from inactive generation records."""

        for user_id, state in tuple(self._users.items()):
            self._prune(state, now)

            if not state.attempts and not state.in_flight:
                del self._users[user_id]

    @contextmanager
    def acquire(
        self,
        user_id: UUID,
    ) -> Iterator[None]:
        """Reserve one generation attempt for an authenticated user."""

        with self._lock:
            now = monotonic()

            state = self._users.get(user_id)

            if state is None:
                if len(self._users) >= AI_GENERATION_MAX_TRACKED_USERS:
                    self._remove_idle_users(now)

                if len(self._users) >= AI_GENERATION_MAX_TRACKED_USERS:
                    raise generation_limit_error(
                        "AI generation capacity reached.",
                        AI_GENERATION_WINDOW_SECONDS,
                    )

                state = _UserGenerationState()

                self._users[user_id] = state

            self._prune(state, now)

            if state.in_flight:
                raise generation_busy_error()

            if len(state.attempts) >= AI_GENERATION_MAX_REQUESTS:
                retry_after = max(
                    1,
                    ceil(AI_GENERATION_WINDOW_SECONDS - (now - state.attempts[0])),
                )

                raise generation_quota_error(retry_after)

            state.attempts.append(now)

            state.in_flight = True

        try:
            yield

        finally:
            with self._lock:
                state.in_flight = False
