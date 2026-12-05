from fastapi.testclient import TestClient


def test_health_endpoint_returns_success(
    api_client: TestClient,
) -> None:
    """The health endpoint should return HTTP 200."""

    response = api_client.get("/health")

    assert response.status_code == 200


def test_health_endpoint_returns_expected_payload(
    api_client: TestClient,
) -> None:
    """The health endpoint should return the expected payload."""

    response = api_client.get("/health")

    assert response.json() == {
        "status": "ok",
        "service": "engineering-operations-copilot",
    }
