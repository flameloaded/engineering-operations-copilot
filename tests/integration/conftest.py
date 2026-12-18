import os
from collections import OrderedDict

import pytest
from pydantic import SecretStr

from app.db.config import DatabaseSettings
from app.modules.auth import rate_limit as auth_rate_limit


@pytest.fixture(autouse=True)
def isolate_authentication_rate_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Give each integration test independent rate-limit state."""

    monkeypatch.setattr(
        auth_rate_limit,
        "_attempts",
        OrderedDict(),
    )


@pytest.fixture
def integration_settings() -> DatabaseSettings:
    """Provide isolated PostgreSQL integration test settings."""

    if os.getenv("ENGOPS_RUN_DB_INTEGRATION") != "1":
        pytest.skip(
            "Set ENGOPS_RUN_DB_INTEGRATION=1 to enable PostgreSQL integration tests."
        )

    return DatabaseSettings(
        _env_file=None,
        host="127.0.0.1",
        port=5434,
        db="engops_test",
        user="engops_test",
        password=SecretStr("engops_test_password"),
        pool_size=5,
        max_overflow=5,
        pool_timeout=10,
        pool_recycle=1800,
        connect_timeout=5,
    )
