"""MCP tool for audited, consultation-scoped read access to one patient record."""

from typing import Any
from uuid import UUID

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from database.connection import DatabaseConfigurationError, DatabaseConnectionError
from services.patient_records import (
    PatientNotFoundError,
    PatientRecordAccessDeniedError,
    read_patient_record,
)


def register_patient_record_tool(server: MCPServer) -> None:
    """Register the patient-record lookup tool."""

    @server.tool()
    def get_patient_record(
        patient_id: str,
        consultation_id: str,
        requesting_user_id: str,
    ) -> dict[str, Any]:
        """Read demographics, conditions, current or unknown-status medications, and
        allergies for the clinician of the given consultation. Every read is audited.
        """
        try:
            parsed_patient_id = UUID(patient_id)
            parsed_consultation_id = UUID(consultation_id)
            parsed_user_id = UUID(requesting_user_id)
        except (ValueError, TypeError, AttributeError):
            raise ToolError(
                "patient_id, consultation_id, and requesting_user_id must be valid UUIDs."
            ) from None

        try:
            return read_patient_record(
                parsed_patient_id,
                consultation_id=parsed_consultation_id,
                requesting_user_id=parsed_user_id,
            )
        except PatientNotFoundError:
            raise ToolError("Patient not found for the supplied patient_id.") from None
        except PatientRecordAccessDeniedError:
            raise ToolError(
                "Patient record access denied for this consultation and clinician."
            ) from None
        except (DatabaseConfigurationError, DatabaseConnectionError):
            raise ToolError(
                "Patient record retrieval is temporarily unavailable."
            ) from None
