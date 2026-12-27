"""Per-request authenticated user context for the remote MCP server."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from collections.abc import Iterator

from app.core.exceptions import UnauthorizedError

_current_user_id: ContextVar[str | None] = ContextVar("twiggy_mcp_user_id", default=None)


def get_current_mcp_user_id() -> str:
    user_id = _current_user_id.get()
    if not user_id:
        raise UnauthorizedError("Unauthenticated MCP request. Provide Authorization: Bearer <token>.")
    return user_id


@contextmanager
def bind_mcp_user(user_id: str) -> Iterator[None]:
    token = _current_user_id.set(user_id)
    try:
        yield
    finally:
        _current_user_id.reset(token)
