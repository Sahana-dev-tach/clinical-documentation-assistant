"""Controlled development endpoints for checking the MCP connection."""

from fastapi import APIRouter, Depends, HTTPException, Request

from app.mcp_client.client import (
    MCPClientError,
    MCPClientService,
    MCPConnectionError,
    MCPInvalidArgumentsError,
    MCPRequestTimeoutError,
    MCPToolExecutionError,
    MCPUnexpectedResponseError,
    MCPUnknownToolError,
)

router = APIRouter(prefix="/dev/mcp", tags=["development"])


def _require_enabled(request: Request) -> None:
    if not getattr(request.app.state, "mcp_dev_endpoints_enabled", False):
        raise HTTPException(
            status_code=404,
            detail="Development MCP endpoints are disabled.",
        )


def get_mcp_client(request: Request) -> MCPClientService:
    """Resolve the lifespan-managed MCP client from application state."""
    client = getattr(request.app.state, "mcp_client", None)
    if client is None:
        raise HTTPException(
            status_code=503,
            detail="MCP client is not initialized.",
        )
    return client


def _raise_mcp_http_error(error: MCPClientError) -> None:
    if isinstance(error, MCPRequestTimeoutError):
        raise HTTPException(status_code=504, detail="MCP server request timed out.")
    if isinstance(error, MCPConnectionError):
        raise HTTPException(status_code=503, detail="MCP server is unavailable.")
    if isinstance(error, MCPUnknownToolError):
        raise HTTPException(status_code=404, detail="MCP tool is not available.")
    if isinstance(error, MCPInvalidArgumentsError):
        raise HTTPException(status_code=422, detail="MCP tool arguments are invalid.")
    if isinstance(error, MCPToolExecutionError):
        raise HTTPException(status_code=502, detail="MCP tool execution failed.")
    if isinstance(error, MCPUnexpectedResponseError):
        raise HTTPException(status_code=502, detail="MCP server returned an invalid response.")
    raise HTTPException(status_code=502, detail="MCP request failed.")


@router.get(
    "/status",
    dependencies=[Depends(_require_enabled)],
)
async def get_mcp_status(
    client: MCPClientService = Depends(get_mcp_client),
) -> dict[str, int | str]:
    """Check connectivity and report the number of registered tools."""
    try:
        tools = await client.list_tools()
    except MCPClientError as exc:
        _raise_mcp_http_error(exc)
    return {"status": "connected", "tool_count": len(tools)}


@router.get(
    "/tools",
    dependencies=[Depends(_require_enabled)],
)
async def list_mcp_tools(
    client: MCPClientService = Depends(get_mcp_client),
) -> dict[str, list[dict[str, str | None]]]:
    """List MCP tool names and descriptions without exposing arbitrary execution."""
    try:
        tools = await client.list_tools()
    except MCPClientError as exc:
        _raise_mcp_http_error(exc)
    return {"tools": tools}


@router.post(
    "/health-check",
    dependencies=[Depends(_require_enabled)],
)
async def call_mcp_health_check(
    client: MCPClientService = Depends(get_mcp_client),
) -> dict[str, object]:
    """Run only the non-clinical MCP health_check tool."""
    try:
        return await client.call_tool("health_check", {})
    except MCPClientError as exc:
        _raise_mcp_http_error(exc)
