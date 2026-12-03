"""MCP tool for creating an approval-gated, unscheduled follow-up request."""

from uuid import UUID

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from database.connection import DatabaseConfigurationError, DatabaseConnectionError
from services.follow_up_requests import (
    ConsultationNotFoundError,
    FollowUpAlreadyScheduledError,
    FollowUpApprovalError,
    FollowUpRequestSaveError,
    InvalidFollowUpRequestError,
    PatientNotFoundError,
    create_follow_up_request as persist_follow_up_request,
)


def register_follow_up_request_tool(server: MCPServer) -> None:
    """Register the doctor-approved follow-up request tool."""

    @server.tool()
    def create_follow_up_request(
        patient_id: str,
        consultation_id: str,
        follow_up_type: str,
        requested_interval_value: int,
        requested_interval_unit: str,
        clinical_reason: str,
        patient_response: str,
        approval_id: str,
    ) -> dict[str, object]:
        """Create a pending-scheduling request; this does not book an appointment."""
        try:
            parsed_patient_id = UUID(patient_id)
            parsed_consultation_id = UUID(consultation_id)
            parsed_approval_id = UUID(approval_id)
        except (ValueError, TypeError, AttributeError):
            raise ToolError(
                "patient_id, consultation_id, and approval_id must be valid UUIDs."
            ) from None

        try:
            return persist_follow_up_request(
                patient_id=parsed_patient_id,
                consultation_id=parsed_consultation_id,
                follow_up_type=follow_up_type,
                interval_value=requested_interval_value,
                interval_unit=requested_interval_unit,
                clinical_reason=clinical_reason,
                patient_response=patient_response,
                approval_id=parsed_approval_id,
            )
        except InvalidFollowUpRequestError as exc:
            raise ToolError(str(exc)) from None
        except PatientNotFoundError:
            raise ToolError("Patient not found for the supplied patient_id.") from None
        except ConsultationNotFoundError:
            raise ToolError(
                "Consultation not found for the supplied patient and consultation_id."
            ) from None
        except FollowUpApprovalError as exc:
            raise ToolError(str(exc)) from None
        except FollowUpAlreadyScheduledError as exc:
            raise ToolError(str(exc)) from None
        except (
            FollowUpRequestSaveError,
            DatabaseConfigurationError,
            DatabaseConnectionError,
        ):
            raise ToolError(
                "Follow-up request creation is temporarily unavailable."
            ) from None
