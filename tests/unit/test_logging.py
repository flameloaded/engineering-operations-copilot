import io
import json
import logging

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.logging import configure_logging, get_logger
from app.main import create_app


def create_test_logger() -> logging.Logger:
    """Create an isolated logger without modifying the global registry."""
    return logging.Logger("engops.test")  # noqa: LOG001


def test_logger_produces_structured_json() -> None:
    """Application logs should contain the required JSON fields."""

    stream = io.StringIO()

    settings = Settings(
        _env_file=None,
        app_env="testing",
        log_level="INFO",
    )

    logger = configure_logging(
        settings,
        logger=create_test_logger(),
        stream=stream,
    )

    logger.info("test_event")

    payload = json.loads(stream.getvalue())

    assert payload["level"] == "INFO"
    assert payload["service"] == "engineering-operations-copilot"
    assert payload["environment"] == "testing"
    assert payload["logger"] == "engops.test"
    assert payload["event"] == "test_event"
    assert payload["timestamp"]


def test_logging_level_filters_debug_messages() -> None:
    """DEBUG records should be filtered when the level is INFO."""

    stream = io.StringIO()

    settings = Settings(
        _env_file=None,
        app_env="testing",
        log_level="INFO",
    )

    logger = configure_logging(
        settings,
        logger=create_test_logger(),
        stream=stream,
    )

    logger.debug("debug_event")
    logger.info("info_event")

    output = stream.getvalue()

    assert "debug_event" not in output
    assert "info_event" in output


def test_reconfiguration_does_not_duplicate_logs() -> None:
    """Repeated configuration must not create duplicate handlers."""

    stream = io.StringIO()

    settings = Settings(
        _env_file=None,
        app_env="testing",
        log_level="INFO",
    )

    logger = create_test_logger()

    configure_logging(
        settings,
        logger=logger,
        stream=stream,
    )

    configure_logging(
        settings,
        logger=logger,
        stream=stream,
    )

    logger.info("single_event")

    records = stream.getvalue().splitlines()

    assert len(logger.handlers) == 1
    assert len(records) == 1
    assert json.loads(records[0])["event"] == "single_event"


def test_get_logger_returns_named_child_logger() -> None:
    """Application components should receive namespaced loggers."""

    logger = get_logger("integrations.github")

    assert logger.name == "engops.integrations.github"


def test_application_lifecycle_logging(
    monkeypatch,
) -> None:
    """Application startup and shutdown should generate log events."""

    stream = io.StringIO()

    settings = Settings(
        _env_file=None,
        app_env="testing",
        log_level="INFO",
        debug=False,
    )

    logger = configure_logging(
        settings,
        logger=create_test_logger(),
        stream=stream,
    )

    monkeypatch.setattr(
        "app.main.configure_logging",
        lambda settings: logger,
    )

    application = create_app(settings)

    with TestClient(application) as client:
        response = client.get("/health")

        assert response.status_code == 200

    records = [json.loads(line) for line in stream.getvalue().splitlines()]

    events = [record["event"] for record in records]

    assert events == [
        "application_started",
        "application_stopped",
    ]
