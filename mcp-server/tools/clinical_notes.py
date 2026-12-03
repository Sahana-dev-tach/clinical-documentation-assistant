"""MCP tool for saving a note with a matching, unused clinician approval."""

from uuid import UUID

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from database.connection import DatabaseConfigurationError, DatabaseConnectionError
from services.clinical_notes import (
    ApprovalVerificationError,
    ClinicalNoteSaveError,
    ConsultationNoteLockedError,
    InvalidClinicalNoteError,
    NoteConsultationNotFoundError,
    NotePatientNotFoundError,
    save_clinical_note as persist_clinical_note,
)


def register_clinical_note_tool(server: MCPServer) -> None:
    """Register the approval-gated clinical note tool."""

    @server.tool()
    def save_clinical_note(
        patient_id: str,
        consultation_id: str,
        approval_id: str,
        content: dict[str, str | None],
    ) -> dict[str, str | int | bool]:
        """Save structured note sections after verifying a matching clinician approval."""
        try:
            parsed_patient_id = UUID(patient_id)
            parsed_consultation_id = UUID(consultation_id)
            parsed_approval_id = UUID(approval_id)
        except (ValueError, TypeError, AttributeError):
            raise ToolError(
                "patient_id, consultation_id, and approval_id must be valid UUIDs."
            ) from None

        try:
            return persist_clinical_note(
                patient_id=parsed_patient_id,
                consultation_id=parsed_consultation_id,
                approval_id=parsed_approval_id,
                content=content,
            )
        except InvalidClinicalNoteError as exc:
            raise ToolError(str(exc)) from None
        except NotePatientNotFoundError:
            raise ToolError("Patient not found for the supplied patient_id.") from None
        except NoteConsultationNotFoundError:
            raise ToolError(
                "Consultation not found for the supplied patient and consultation_id."
            ) from None
        except ApprovalVerificationError as exc:
            raise ToolError(str(exc)) from None
        except ConsultationNoteLockedError:
            raise ToolError(
                "This consultation already has a signed clinical note. "
                "Signed notes are locked and cannot be replaced."
            ) from None
        except (
            ClinicalNoteSaveError,
            DatabaseConfigurationError,
            DatabaseConnectionError,
        ):
            raise ToolError(
                "Clinical note saving is temporarily unavailable."
            ) from None
