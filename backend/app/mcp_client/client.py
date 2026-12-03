"""Reusable Streamable HTTP client for the independent MCP server."""

import asyncio
import logging
import re
from collections.abc import Awaitable
from copy import deepcopy
from typing import Any, TypeVar

from httpx2 import HTTPError, TimeoutException
from jsonschema import validate
from jsonschema.exceptions import SchemaError, ValidationError
from mcp import Client
from mcp.client.streamable_http import StreamableHTTPError
from mcp.shared.exceptions import MCPError
from pydantic import ValidationError as PydanticValidationError

from app.core.tracing import traced_operation

logger = logging.getLogger(__name__)
_T = TypeVar("_T")
_TRACEABLE_TOOL_NAME = re.compile(r"[A-Za-z0-9_.-]{1,64}")


class MCPClientError(RuntimeError):
    """Base error for safe MCP client failures."""


class MCPConnectionError(MCPClientError):
    """Raised when the MCP server cannot be reached or its session is lost."""


class MCPRequestTimeoutError(MCPClientError):
    """Raised when an MCP connection or request exceeds its configured deadline."""


class MCPUnknownToolError(MCPClientError):
    """Raised when the connected server does not advertise the requested tool."""


class MCPInvalidArgumentsError(MCPClientError):
    """Raised when arguments do not satisfy the discovered tool input schema."""


class MCPToolExecutionError(MCPClientError):
    """Raised when an MCP tool reports an execution error."""


class MCPUnexpectedResponseError(MCPClientError):
    """Raised when the MCP server returns a response outside the expected shape."""


def _transport_error_kind(error: BaseException) -> str | None:
    if isinstance(error, ExceptionGroup):
        kinds = [_transport_error_kind(item) for item in error.exceptions]
        if not kinds or any(kind is None for kind in kinds):
            return None
        if "timeout" in kinds:
            return "timeout"
        if "unexpected" in kinds:
            return "unexpected"
        return "connection"
    if isinstance(error, (TimeoutError, TimeoutException)):
        return "timeout"
    if isinstance(error, PydanticValidationError):
        return "unexpected"
    if isinstance(error, (HTTPError, MCPError, StreamableHTTPError)):
        return "connection"
    return None


class MCPClientService:
    """Owns one SDK client for the FastAPI application lifespan."""

    def __init__(
        self,
        server_url: str | None,
        *,
        timeout_seconds: float = 5.0,
    ) -> None:
        self._server_url = server_url
        self._timeout_seconds = timeout_seconds
        self._client: Client | None = None
        self._tool_schemas: dict[str, dict[str, Any]] = {}
        self._connection_lock = asyncio.Lock()

    async def start(self) -> None:
        """Connect and discover tools without making MCP a startup dependency."""
        if self._server_url is None:
            return
        try:
            async with asyncio.timeout(self._timeout_seconds):
                await self.list_tools()
        except MCPClientError:
            await self.close()
            logger.warning(
                "MCP server was unavailable during startup; "
                "the API will continue and retry on demand."
            )
        except TimeoutError:
            await self.close()
            logger.warning(
                "MCP startup connection timed out; "
                "the API will continue and retry on demand."
            )

    async def close(self) -> None:
        """Close the SDK client and its Streamable HTTP session."""
        async with self._connection_lock:
            client = self._client
            self._client = None
            self._tool_schemas.clear()
            if client is None:
                return
            try:
                async with asyncio.timeout(self._timeout_seconds):
                    await client.__aexit__(None, None, None)
            except (TimeoutError, TimeoutException, HTTPError, MCPError, StreamableHTTPError):
                logger.warning("MCP client session did not close cleanly.")
            except ExceptionGroup as exc:
                if _transport_error_kind(exc) is None:
                    raise
                logger.warning("MCP client session did not close cleanly.")

    async def list_tools(self) -> list[dict[str, str | None]]:
        """Discover tool names and descriptions from the MCP server."""
        with traced_operation(
            "mcp.list_tools",
            run_type="tool",
            metadata={"component": "mcp_client", "mcp_operation": "list_tools"},
            tags=["mcp"],
        ) as run:
            tools = await self._list_tools()
            run.end(
                outputs={
                    "tool_count": len(tools),
                    "tool_names": [tool["name"] for tool in tools],
                }
            )
            return tools

    async def _list_tools(self) -> list[dict[str, str | None]]:
        client = await self._ensure_connected()
        result = await self._perform(client.list_tools(), "tool discovery")
        tools = getattr(result, "tools", None)
        if not isinstance(tools, list):
            await self.close()
            raise MCPUnexpectedResponseError(
                "MCP server returned an invalid tool listing."
            )

        schemas: dict[str, dict[str, Any]] = {}
        summaries: list[dict[str, str | None]] = []
        for tool in tools:
            name = getattr(tool, "name", None)
            input_schema = getattr(tool, "input_schema", None)
            description = getattr(tool, "description", None)
            if (
                not isinstance(name, str)
                or not name
                or not isinstance(input_schema, dict)
                or (description is not None and not isinstance(description, str))
            ):
                await self.close()
                raise MCPUnexpectedResponseError(
                    "MCP server returned an invalid tool definition."
                )
            schemas[name] = input_schema
            summaries.append({"name": name, "description": description})

        self._tool_schemas = schemas
        return summaries

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Call one discovered tool and return its structured result.

        Traces record only the tool name, argument key names, and result key names.
        Argument and result values are never added to trace data.
        """
        tool_label = (
            name
            if isinstance(name, str) and _TRACEABLE_TOOL_NAME.fullmatch(name)
            else "<invalid>"
        )
        argument_keys = sorted(map(str, arguments)) if isinstance(arguments, dict) else []
        with traced_operation(
            f"mcp.call_tool:{tool_label}",
            run_type="tool",
            inputs={"tool_name": tool_label, "argument_keys": argument_keys},
            metadata={
                "component": "mcp_client",
                "mcp_operation": "call_tool",
                "mcp_tool": tool_label,
            },
            tags=["mcp"],
        ) as run:
            result = await self._call_tool(name, arguments)
            run.end(outputs={"result_keys": sorted(map(str, result))})
            return result

    async def _call_tool(
        self,
        name: str,
        arguments: dict[str, Any] | None,
    ) -> dict[str, Any]:
        if not isinstance(name, str) or not name:
            raise MCPUnknownToolError("An MCP tool name is required.")

        client = await self._ensure_connected()
        if name not in self._tool_schemas:
            await self.list_tools()
        schema = self._tool_schemas.get(name)
        if schema is None:
            raise MCPUnknownToolError(f"MCP tool '{name}' is not available.")

        safe_arguments = {} if arguments is None else arguments
        if not isinstance(safe_arguments, dict):
            raise MCPInvalidArgumentsError("MCP tool arguments must be an object.")
        validation_schema = deepcopy(schema)
        if (
            validation_schema.get("type") == "object"
            and "additionalProperties" not in validation_schema
        ):
            validation_schema["additionalProperties"] = False
        try:
            validate(instance=safe_arguments, schema=validation_schema)
        except ValidationError:
            raise MCPInvalidArgumentsError(
                f"Arguments are invalid for MCP tool '{name}'."
            ) from None
        except SchemaError:
            raise MCPUnexpectedResponseError(
                "MCP server advertised an invalid tool schema."
            ) from None

        result = await self._perform(
            client.call_tool(name, safe_arguments),
            f"tool '{name}'",
        )
        if getattr(result, "is_error", False):
            raise MCPToolExecutionError(
                f"MCP tool '{name}' reported an execution error."
            )
        structured_content = getattr(result, "structured_content", None)
        if not isinstance(structured_content, dict):
            raise MCPUnexpectedResponseError(
                f"MCP tool '{name}' returned no structured result."
            )
        return structured_content

    async def _ensure_connected(self) -> Client:
        if self._client is not None:
            return self._client
        if self._server_url is None:
            raise MCPConnectionError("MCP_SERVER_URL is not configured.")

        async with self._connection_lock:
            if self._client is not None:
                return self._client
            client = Client(
                self._server_url,
                read_timeout_seconds=self._timeout_seconds,
            )
            await self._perform(
                client.__aenter__(),
                "connection",
                invalidate_on_error=False,
            )
            self._client = client
            return client

    async def _perform(
        self,
        operation: Awaitable[_T],
        description: str,
        *,
        invalidate_on_error: bool = True,
    ) -> _T:
        try:
            async with asyncio.timeout(self._timeout_seconds):
                return await operation
        except (TimeoutError, TimeoutException):
            if invalidate_on_error:
                await self.close()
            raise MCPRequestTimeoutError(
                f"MCP {description} timed out."
            ) from None
        except ExceptionGroup as exc:
            kind = _transport_error_kind(exc)
            if kind is None:
                raise
            if invalidate_on_error:
                await self.close()
            if kind == "timeout":
                raise MCPRequestTimeoutError(
                    f"MCP {description} timed out."
                ) from None
            if kind == "unexpected":
                raise MCPUnexpectedResponseError(
                    "MCP server returned an invalid protocol response."
                ) from None
            raise MCPConnectionError(
                f"MCP {description} failed because the server connection ended."
            ) from None
        except (HTTPError, MCPError, StreamableHTTPError):
            if invalidate_on_error:
                await self.close()
            raise MCPConnectionError(
                f"MCP {description} failed because the server connection ended."
            ) from None
        except PydanticValidationError:
            if invalidate_on_error:
                await self.close()
            raise MCPUnexpectedResponseError(
                "MCP server returned an invalid protocol response."
            ) from None
