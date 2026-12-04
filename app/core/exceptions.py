"""Domain exception hierarchy shared across transport-agnostic services."""

from __future__ import annotations


class DomainError(Exception):
    """Base error raised by LabLedger domain services."""

    status_code: int = 400
    title: str = "Bad Request"

    def __init__(self, message: str, *, field: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.field = field


class ValidationError(DomainError):
    """Raised when domain or input validation fails."""

    status_code = 422
    title = "Validation Error"


class NotFoundError(DomainError):
    """Raised when a requested resource does not exist."""

    status_code = 404
    title = "Not Found"


class ConflictError(DomainError):
    """Raised on uniqueness violations, cycles, or scheduling conflicts."""

    status_code = 409
    title = "Conflict"


class AuthenticationError(DomainError):
    """Raised when credentials or session/API tokens are invalid."""

    status_code = 401
    title = "Unauthorized"


class AuthorizationError(DomainError):
    """Raised when an authenticated user lacks required permissions."""

    status_code = 403
    title = "Forbidden"
