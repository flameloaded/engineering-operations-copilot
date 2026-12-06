from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from app.db.config import DatabaseSettings

DATABASE_ENVIRONMENT_VARIABLES = (
    "POSTGRES_HOST",
    "POSTGRES_PORT",
    "POSTGRES_DB",
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
    "POSTGRES_POOL_SIZE",
    "POSTGRES_MAX_OVERFLOW",
    "POSTGRES_POOL_TIMEOUT",
    "POSTGRES_POOL_RECYCLE",
    "POSTGRES_CONNECT_TIMEOUT",
)


@pytest.fixture(autouse=True)
def isolate_database_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Prevent external database settings from affecting tests."""

    for variable in DATABASE_ENVIRONMENT_VARIABLES:
        monkeypatch.delenv(
            variable,
            raising=False,
        )


def test_default_database_settings() -> None:
    """Database settings should use the expected local defaults."""

    settings = DatabaseSettings(
        _env_file=None,
        password=SecretStr("synthetic-test-password"),
    )

    assert settings.host == "127.0.0.1"
    assert settings.port == 5433
    assert settings.db == "engops"
    assert settings.user == "engops"


def test_database_settings_load_environment_file(
    tmp_path: Path,
) -> None:
    """Database configuration should load from a dotenv file."""

    env_file = tmp_path / ".env.postgres"

    env_file.write_text(
        "POSTGRES_HOST=localhost\n"
        "POSTGRES_PORT=5434\n"
        "POSTGRES_DB=engops_test\n"
        "POSTGRES_USER=test_user\n"
        "POSTGRES_PASSWORD=synthetic-test-password\n",
        encoding="utf-8",
    )

    settings = DatabaseSettings(
        _env_file=env_file,
    )

    assert settings.host == "localhost"
    assert settings.port == 5434
    assert settings.db == "engops_test"
    assert settings.user == "test_user"

    assert settings.password.get_secret_value() == "synthetic-test-password"


def test_database_environment_variable_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Environment variables should override default values."""

    monkeypatch.setenv("POSTGRES_HOST", "database")
    monkeypatch.setenv("POSTGRES_PORT", "5432")
    monkeypatch.setenv(
        "POSTGRES_PASSWORD",
        "synthetic-test-password",
    )

    settings = DatabaseSettings(
        _env_file=None,
    )

    assert settings.host == "database"
    assert settings.port == 5432


def test_database_password_is_required() -> None:
    """Database configuration must require a password."""

    with pytest.raises(ValidationError):
        DatabaseSettings(
            _env_file=None,
        )


@pytest.mark.parametrize(
    "password",
    [
        "",
        "   ",
        "replace_with_a_secure_local_password",
    ],
)
def test_invalid_database_password_is_rejected(
    password: str,
) -> None:
    """Empty and placeholder passwords must be rejected."""

    with pytest.raises(ValidationError):
        DatabaseSettings(
            _env_file=None,
            password=SecretStr(password),
        )


@pytest.mark.parametrize(
    "port",
    [
        "0",
        "65536",
        "not-a-port",
    ],
)
def test_invalid_database_port_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
    port: str,
) -> None:
    """Database ports must be valid integers in the permitted range."""

    monkeypatch.setenv(
        "POSTGRES_PORT",
        port,
    )

    with pytest.raises(ValidationError):
        DatabaseSettings(
            _env_file=None,
            password=SecretStr("synthetic-test-password"),
        )


def test_database_url_preserves_special_characters() -> None:
    """Connection URLs should preserve passwords and mask their display."""

    password = "synthetic@password:/#%"

    settings = DatabaseSettings(
        _env_file=None,
        password=SecretStr(password),
    )

    url = settings.database_url

    assert url.drivername == "postgresql+psycopg"
    assert url.username == "engops"
    assert url.password == password
    assert url.host == "127.0.0.1"
    assert url.port == 5433
    assert url.database == "engops"

    assert password not in str(url)
    assert password not in repr(settings)
    assert "***" in str(url)


@pytest.mark.parametrize(
    "variable,value",
    [
        ("POSTGRES_POOL_SIZE", "0"),
        ("POSTGRES_POOL_SIZE", "51"),
        ("POSTGRES_MAX_OVERFLOW", "-1"),
        ("POSTGRES_POOL_TIMEOUT", "0"),
        ("POSTGRES_POOL_RECYCLE", "0"),
        ("POSTGRES_CONNECT_TIMEOUT", "61"),
    ],
)
def test_invalid_connection_pool_settings(
    monkeypatch: pytest.MonkeyPatch,
    variable: str,
    value: str,
) -> None:
    """Reject invalid database connection pool settings."""

    monkeypatch.setenv(variable, value)

    with pytest.raises(ValidationError):
        DatabaseSettings(
            _env_file=None,
            password=SecretStr("synthetic-test-password"),
        )
