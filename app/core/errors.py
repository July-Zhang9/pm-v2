"""Unified error hierarchy. All business errors extend AppError."""
from typing import Any


class AppError(Exception):
    """Base application error with HTTP mapping."""
    status_code: int = 500
    code: str = "internal_error"
    message: str = "Internal server error"

    def __init__(self, message: str = "", detail: Any = None):
        self.message = message or self.message
        self.detail = detail
        super().__init__(self.message)

    def to_dict(self) -> dict:
        result = {"code": self.code, "message": self.message}
        if self.detail is not None:
            result["detail"] = self.detail
        return result


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"
    message = "Resource not found"


class PermissionDeniedError(AppError):
    status_code = 403
    code = "permission_denied"
    message = "Permission denied"


class ValidationError(AppError):
    status_code = 422
    code = "validation_error"
    message = "Validation failed"


class UpstreamError(AppError):
    status_code = 502
    code = "upstream_error"
    message = "Upstream service error"


class BudgetExceededError(AppError):
    status_code = 429
    code = "budget_exceeded"
    message = "Budget exceeded"


class AuthenticationError(AppError):
    status_code = 401
    code = "authentication_error"
    message = "Authentication failed"


def setup_exception_handlers(app):
    """Register exception handlers for all AppError types on a FastAPI app."""
    from fastapi import Request
    from fastapi.responses import JSONResponse

    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError):
        return JSONResponse(
            status_code=exc.status_code,
            content=exc.to_dict(),
        )

    @app.exception_handler(404)
    async def not_found_handler(request: Request, exc):
        return JSONResponse(
            status_code=404,
            content={"code": "not_found", "message": "Route not found"},
        )
