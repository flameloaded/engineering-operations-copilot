class AppError(Exception):
    """Base exception for expected application errors."""

    def __init__(
        self,
        *,
        code: str,
        message: str,
        status_code: int,
    ) -> None:
        if not 400 <= status_code <= 599:
            raise ValueError("Application errors must use a 4xx or 5xx status code.")

        super().__init__(message)

        self.code = code
        self.message = message
        self.status_code = status_code


class BadRequestError(AppError):
    """Raised when a business operation receives invalid input."""

    def __init__(
        self,
        message: str = "The request could not be processed.",
        *,
        code: str = "BAD_REQUEST",
    ) -> None:
        super().__init__(
            code=code,
            message=message,
            status_code=400,
        )


class NotFoundError(AppError):
    """Raised when a requested resource does not exist."""

    def __init__(
        self,
        message: str = "The requested resource could not be found.",
        *,
        code: str = "NOT_FOUND",
    ) -> None:
        super().__init__(
            code=code,
            message=message,
            status_code=404,
        )


class ConflictError(AppError):
    """Raised when an operation conflicts with existing data."""

    def __init__(
        self,
        message: str = "The operation conflicts with existing data.",
        *,
        code: str = "CONFLICT",
    ) -> None:
        super().__init__(
            code=code,
            message=message,
            status_code=409,
        )


class UnauthorizedError(AppError):
    """Raised when authentication is required."""

    def __init__(
        self,
        message: str = "Authentication is required.",
        *,
        code: str = "UNAUTHORIZED",
    ) -> None:
        super().__init__(
            code=code,
            message=message,
            status_code=401,
        )


class ForbiddenError(AppError):
    """Raised when a user lacks the required permission."""

    def __init__(
        self,
        message: str = "You do not have permission for this operation.",
        *,
        code: str = "FORBIDDEN",
    ) -> None:
        super().__init__(
            code=code,
            message=message,
            status_code=403,
        )


class ServiceUnavailableError(AppError):
    """Raised when a required external service is unavailable."""

    def __init__(
        self,
        message: str = "A required service is temporarily unavailable.",
        *,
        code: str = "SERVICE_UNAVAILABLE",
    ) -> None:
        super().__init__(
            code=code,
            message=message,
            status_code=503,
        )
