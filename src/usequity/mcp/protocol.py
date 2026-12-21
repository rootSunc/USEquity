"""MCP over stdio. The protocol lives in the core; the tools are this market's."""

from equitylake_core.app.mcp import (
    INTERNAL_ERROR,
    INVALID_PARAMS,
    INVALID_REQUEST,
    METHOD_NOT_FOUND,
    PARSE_ERROR,
    PROTOCOL_VERSION,
    Server,
    Tool,
    ToolError,
    dispatch,
    handle_message,
    handle_payload,
    serve_stdio,
)

__all__ = [
    "INTERNAL_ERROR",
    "INVALID_PARAMS",
    "INVALID_REQUEST",
    "METHOD_NOT_FOUND",
    "PARSE_ERROR",
    "PROTOCOL_VERSION",
    "Server",
    "Tool",
    "ToolError",
    "dispatch",
    "handle_message",
    "handle_payload",
    "serve_stdio",
]
