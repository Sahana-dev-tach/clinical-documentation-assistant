"""MCP tool for recording safe, non-clinical audit events."""

from uuid import UUID, uuid4

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from sqlalchemy.exc import SQLAlchemyError

from database.connection import (
    DatabaseConfigurationError,
    DatabaseConnectionError,
    get_session_factory,
)
from services.audit_events import (
    PUBLIC_ACTIONS,
    InvalidAuditEventError,
    append_audit_event,
)


def register_audit_event_tool(server: MCPServer) -> None:
    """Register the restricted, append-only audit event tool."""

    @server.tool()
    def record_audit_event(
        action: str,
        record_type: str,
        record_id: str,
        outcome: str,
        correlation_id: str | None = None,
        details: dict[str, str | int] | None = None,
    ) -> dict[str, str]:
        """Record a validated event as the MCP service, never as a claimed user."""
        try:
            parsed_record_id = UUID(record_id)
            parsed_correlation_id = (
                UUID(correlation_id) if correlation_id else uuid4()
            )
        except (ValueError, TypeError, AttributeError):
            raise ToolError(
                "record_id and correlation_id, when provided, must be valid UUIDs."
            ) from None

        if action not in PUBLIC_ACTIONS:
            raise ToolError("action is not allowed through this public tool.")
        if record_type not in {"mcp_tool", "application"}:
            raise ToolError("record_type must be mcp_tool or application.")

        try:
            with get_session_factory().begin() as session:
                event_id = append_audit_event(
                    session,
                    action=action,
                    record_type=record_type,
                    record_id=parsed_record_id,
                    outcome=outcome,
                    correlation_id=parsed_correlation_id,
                    details=details,
                )
        except InvalidAuditEventError as exc:
            raise ToolError(str(exc)) from None
        except (
            DatabaseConfigurationError,
            DatabaseConnectionError,
            SQLAlchemyError,
        ):
            raise ToolError("Audit event recording is temporarily unavailable.") from None

        return {
            "event_id": str(event_id),
            "outcome": outcome,
            "actor_type": "service",
            "actor_identifier": "clinical-documentation-mcp",
            "correlation_id": str(parsed_correlation_id),
        }
