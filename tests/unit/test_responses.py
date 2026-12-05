import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, ValidationError

from app.schemas.responses import (
    ErrorResponse,
    PaginatedResponse,
    PaginationMeta,
    PaginationParams,
    SuccessResponse,
)


def test_success_response() -> None:
    """Successful responses should follow the standard schema."""

    response = SuccessResponse[str].create(
        data="GitHub connected",
        message="Connection successful.",
    )

    assert response.model_dump() == {
        "success": True,
        "message": "Connection successful.",
        "data": "GitHub connected",
    }


def test_typed_response_rejects_invalid_data() -> None:
    """Generic response models should validate their data type."""

    with pytest.raises(ValidationError):
        SuccessResponse[int].model_validate({"data": "invalid-integer"})


def test_paginated_response() -> None:
    """Paginated responses should contain accurate metadata."""

    response = PaginatedResponse[str].create(
        data=["Task A", "Task B"],
        pagination=PaginationParams(
            page=1,
            page_size=2,
        ),
        total=45,
    )

    assert response.success is True
    assert response.meta.total_pages == 23

    assert response.model_dump()["meta"] == {
        "page": 1,
        "page_size": 2,
        "total": 45,
        "total_pages": 23,
    }


def test_empty_pagination() -> None:
    """An empty collection should contain zero available pages."""

    response = PaginatedResponse[str].create(
        data=[],
        pagination=PaginationParams(),
        total=0,
    )

    assert response.data == []
    assert response.meta.total == 0
    assert response.meta.total_pages == 0


def test_pagination_offset() -> None:
    """Pagination should calculate the correct database offset."""

    pagination = PaginationParams(
        page=3,
        page_size=20,
    )

    assert pagination.offset == 40


@pytest.mark.parametrize(
    "page,page_size",
    [
        (0, 20),
        (1, 0),
        (1, 101),
    ],
)
def test_invalid_pagination_parameters(
    page: int,
    page_size: int,
) -> None:
    """Invalid pagination parameters should be rejected."""

    with pytest.raises(ValidationError):
        PaginationParams(
            page=page,
            page_size=page_size,
        )


def test_negative_total_is_rejected() -> None:
    """The total number of records cannot be negative."""

    with pytest.raises(ValidationError):
        PaginationMeta(total=-1)


def test_inconsistent_page_is_rejected() -> None:
    """A page cannot contain more records than its page size."""

    with pytest.raises(
        ValidationError,
        match="Returned records exceed",
    ):
        PaginatedResponse[str].create(
            data=["Task A", "Task B", "Task C"],
            pagination=PaginationParams(
                page=1,
                page_size=2,
            ),
            total=10,
        )


def test_out_of_range_page_returns_empty_collection() -> None:
    """Pages beyond the available results may return no records."""

    response = PaginatedResponse[str].create(
        data=[],
        pagination=PaginationParams(
            page=10,
            page_size=20,
        ),
        total=45,
    )

    assert response.data == []
    assert response.meta.total_pages == 3


def test_http_error_matches_response_schema(
    api_client: TestClient,
) -> None:
    """HTTP errors should match the shared error response model."""

    response = api_client.get("/nonexistent")

    payload = ErrorResponse.model_validate(response.json())

    assert response.status_code == 404
    assert payload.success is False
    assert payload.error.code == "NOT_FOUND"


def test_openapi_includes_error_response_schema(
    api_app: FastAPI,
) -> None:
    """OpenAPI should document the shared error response."""

    schema = api_app.openapi()

    error_response = schema["paths"]["/health"]["get"]["responses"]["500"]

    assert "application/json" in error_response["content"]

    response_schema = error_response["content"]["application/json"]["schema"]

    assert "$ref" in response_schema

    model_name = response_schema["$ref"].rsplit(
        "/",
        1,
    )[-1]

    properties = schema["components"]["schemas"][model_name]["properties"]

    assert "success" in properties
    assert "error" in properties


def test_business_endpoint_uses_typed_response() -> None:
    """FastAPI should serialise typed business responses."""

    class TaskSummary(BaseModel):
        id: str
        title: str

    application = FastAPI()

    @application.get(
        "/test/tasks",
        response_model=PaginatedResponse[TaskSummary],
    )
    async def get_tasks() -> PaginatedResponse[TaskSummary]:
        return PaginatedResponse[TaskSummary].create(
            data=[
                TaskSummary(
                    id="ENG-001",
                    title="Implement authentication",
                )
            ],
            pagination=PaginationParams(),
            total=1,
        )

    with TestClient(application) as client:
        response = client.get("/test/tasks")

    assert response.status_code == 200

    assert response.json() == {
        "success": True,
        "message": "Records retrieved successfully.",
        "data": [
            {
                "id": "ENG-001",
                "title": "Implement authentication",
            }
        ],
        "meta": {
            "page": 1,
            "page_size": 20,
            "total": 1,
            "total_pages": 1,
        },
    }


def test_page_records_exceed_total_is_rejected() -> None:
    """Returned records must not exceed the total record count."""

    with pytest.raises(
        ValidationError,
        match="Returned records exceed the total record count.",
    ):
        PaginatedResponse[str].create(
            data=[
                "Task A",
                "Task B",
            ],
            pagination=PaginationParams(
                page=3,
                page_size=10,
            ),
            total=21,
        )
