"""Domain exceptions mapped cleanly to HTTP status codes and structured MCP errors."""

from __future__ import annotations

from typing import Any


class TwiggyError(Exception):
    status_code: int = 400
    code: str = "BAD_REQUEST"

    def __init__(self, message: str, *, code: str | None = None, status_code: int | None = None, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "error": {
                "code": self.code,
                "message": self.message,
            }
        }
        if self.details:
            payload["error"]["details"] = self.details
        return payload


class UnauthorizedError(TwiggyError):
    status_code = 401
    code = "UNAUTHORIZED"


class ForbiddenError(TwiggyError):
    status_code = 403
    code = "FORBIDDEN"


class NotFoundError(TwiggyError):
    status_code = 404
    code = "NOT_FOUND"


class ConflictError(TwiggyError):
    status_code = 409
    code = "CONFLICT"


class GuardrailError(TwiggyError):
    status_code = 422
    code = "GUARDRAIL_VIOLATION"
