"""MCP tool for recording that a signed note's follow-up plan needs no request."""

from typing import Any
from uuid import UUID

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from database.connection import DatabaseConfigurationError, DatabaseConnectionError
from services.follow_up_decisions import (
    FollowUpDecisionConsultationNotFoundError,
    FollowUpDecisionError,
    FollowUpDecisionSaveError,
    record_follow_up_not_needed as persist_decision,
)


def register_follow_up_decision_tool(server: MCPServer) -> None:
    """Register the "no follow-up request needed" tool."""

    @server.tool()
    def record_follow_up_not_needed(
        patient_id: str,
        consultation_id: str,
        clinician_user_id: str,
        reason: str,
    ) -> dict[str, Any]:
        """Record the clinician's decision that no follow-up request is needed.

        reason is one of: arranged_elsewhere, plan_changed, patient_declined.
        """
        try:
            ids = [UUID(value) for value in (patient_id, consultation_id, clinician_user_id)]
        except (ValueError, TypeError, AttributeError):
            raise ToolError(
                "patient_id, consultation_id, and clinician_user_id must be valid UUIDs."
            ) from None
        try:
            return persist_decision(
                patient_id=ids[0], consultation_id=ids[1], clinician_user_id=ids[2], reason=reason
            )
        except FollowUpDecisionError as exc:
            raise ToolError(str(exc)) from None
        except FollowUpDecisionConsultationNotFoundError:
            raise ToolError(
                "Consultation not found for the supplied patient and consultation_id."
            ) from None
        except (FollowUpDecisionSaveError, DatabaseConfigurationError, DatabaseConnectionError):
            raise ToolError("Recording the follow-up decision is temporarily unavailable.") from None
