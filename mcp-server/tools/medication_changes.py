"""MCP tool for saving clinician-approved medication changes with an unused approval."""

from typing import Any
from uuid import UUID

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from database.connection import DatabaseConfigurationError, DatabaseConnectionError
from services.medication_changes import (
    InvalidMedicationChangeError,
    MedicationApprovalError,
    MedicationConsultationNotFoundError,
    MedicationNotActiveError,
    MedicationPatientNotFoundError,
    MedicationSaveError,
    save_medication_changes as persist_medication_changes,
)


def register_medication_changes_tool(server: MCPServer) -> None:
    """Register the approval-gated medication changes tool."""

    @server.tool()
    def save_medication_changes(
        patient_id: str,
        consultation_id: str,
        approval_id: str,
        changes: list[dict[str, str | None]],
    ) -> dict[str, Any]:
        """Apply an approved batch of medication changes to the patient's medication
        record. Verifies the approval against the exact batch and uses it once. This is
        documentation only: it does not send or issue a prescription.
        """
        try:
            ids = [UUID(patient_id), UUID(consultation_id), UUID(approval_id)]
        except (ValueError, TypeError, AttributeError):
            raise ToolError(
                "patient_id, consultation_id, and approval_id must be valid UUIDs."
            ) from None
        try:
            return persist_medication_changes(
                patient_id=ids[0], consultation_id=ids[1], approval_id=ids[2], changes=changes
            )
        except (InvalidMedicationChangeError, MedicationApprovalError) as exc:
            raise ToolError(str(exc)) from None
        except MedicationPatientNotFoundError:
            raise ToolError("Patient not found for the supplied patient_id.") from None
        except MedicationConsultationNotFoundError:
            raise ToolError(
                "Consultation not found for the supplied patient and consultation_id."
            ) from None
        except MedicationNotActiveError:
            raise ToolError(
                "A medication to change or discontinue is not active for this patient."
            ) from None
        except (MedicationSaveError, DatabaseConfigurationError, DatabaseConnectionError):
            raise ToolError("Medication saving is temporarily unavailable.") from None
