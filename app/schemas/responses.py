from typing import Literal, Self

from pydantic import (
    BaseModel,
    Field,
    computed_field,
    model_validator,
)


class SuccessResponse[T](BaseModel):
    """Standard response for successful API operations."""

    success: Literal[True] = True
    message: str = "Request completed successfully."
    data: T

    @classmethod
    def create(
        cls,
        data: T,
        *,
        message: str = "Request completed successfully.",
    ) -> Self:
        """Construct a successful API response."""

        return cls(
            message=message,
            data=data,
        )


class ErrorDetail(BaseModel):
    """Machine-readable and human-readable error information."""

    code: str
    message: str


class ErrorResponse(BaseModel):
    """Standard response for unsuccessful API operations."""

    success: Literal[False] = False
    error: ErrorDetail


class PaginationParams(BaseModel):
    """Validated pagination parameters."""

    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)

    @property
    def offset(self) -> int:
        """Calculate the number of records to skip."""

        return (self.page - 1) * self.page_size


class PaginationMeta(PaginationParams):
    """Metadata describing a paginated result."""

    total: int = Field(ge=0)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def total_pages(self) -> int:
        """Calculate the total number of available pages."""

        return (self.total + self.page_size - 1) // self.page_size


class PaginatedResponse[T](BaseModel):
    """Standard response for paginated API collections."""

    success: Literal[True] = True
    message: str = "Records retrieved successfully."
    data: list[T]
    meta: PaginationMeta

    @model_validator(mode="after")
    def validate_page(self) -> Self:
        """Ensure the result is consistent with its metadata."""

        if len(self.data) > self.meta.page_size:
            raise ValueError("Returned records exceed the configured page size.")

        if self.data and self.meta.offset + len(self.data) > self.meta.total:
            raise ValueError("Returned records exceed the total record count.")

        return self

    @classmethod
    def create(
        cls,
        data: list[T],
        *,
        pagination: PaginationParams,
        total: int,
        message: str = "Records retrieved successfully.",
    ) -> Self:
        """Construct a paginated API response."""

        return cls(
            message=message,
            data=data,
            meta=PaginationMeta(
                page=pagination.page,
                page_size=pagination.page_size,
                total=total,
            ),
        )
