"""Errors the model can act on. Both subclass ToolError so the SDK returns them as isError results."""

from __future__ import annotations

from mcp.server.mcpserver.exceptions import ToolError


class InputError(ToolError):
    """The caller's arguments cannot work; the message says what to change."""


class UpstreamError(ToolError):
    """The upstream API failed after retries, or answered with an error body."""

    def __init__(self, message: str, *, status: int | None = None, body: object = None):
        super().__init__(message)
        self.status = status
        self.body = body
