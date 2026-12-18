from collections import OrderedDict, deque
from time import monotonic

from fastapi import Request

from app.core.exceptions import AppError

# Single-process, best-effort local protection; a shared gateway limit is required before deployment.
_attempts: OrderedDict[str, deque[float]] = OrderedDict()


def allow_attempt(request: Request) -> None:
    key = request.client.host if request.client else "unknown"
    current = monotonic()
    history = _attempts.setdefault(key, deque())
    _attempts.move_to_end(key)
    if len(_attempts) > 4096:
        _attempts.popitem(last=False)
    while history and current - history[0] >= 60:
        history.popleft()
    if len(history) >= 8:
        raise AppError(
            code="RATE_LIMIT_EXCEEDED", message="Try again later.", status_code=429
        )
    history.append(current)
