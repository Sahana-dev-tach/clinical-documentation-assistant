"""MCP tools that record a clinician's approval of exact, reviewed content."""

from typing import Any
from uuid import UUID

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from database.connection import DatabaseConfigurationError, DatabaseConnectionError
from services.approvals import (
    ApprovalConsultationNotFoundError,
    ApprovalNotPermittedError,
    ApprovalPatientNotFoundError,
    ApprovalRequestError,
    ApprovalSaveError,
    record_clinical_note_approval,
    record_follow_up_approval,
    record_medication_changes_approval,
)
from services.clinical_notes import InvalidClinicalNoteError
from services.follow_up_requests import InvalidFollowUpRequestError
from services.medication_changes import InvalidMedicationChangeError

_NOT_PERMITTED_MESSAGES = {
    "approver_not_consultation_clinician": (
        "Only the consultation's clinician may approve this content."
    ),
    "consultation_not_eligible": (
        "Content can only be approved for an in-progress or completed consultation."
    ),
    "note_requires_in_progress_visit": (
        "A clinical note can only be approved for an in-progress visit."
    ),
    "note_locked": (
        "This consultation already has a signed clinical note. "
        "Signed notes are locked and cannot be replaced."
    ),
}


def _parse_ids(*values: str) -> list[UUID]:
    try:
        return [UUID(value) for value in values]
    except (ValueError, TypeError, AttributeError):
        raise ToolError(
            "patient_id, consultation_id, and approving_user_id must be valid UUIDs."
        ) from None


def _run(operation: Any, **kwargs: Any) -> dict[str, Any]:
    try:
        return operation(**kwargs)
    except (ApprovalRequestError, InvalidClinicalNoteError, InvalidFollowUpRequestError,
            InvalidMedicationChangeError) as exc:
        raise ToolError(str(exc)) from None
    except ApprovalPatientNotFoundError:
        raise ToolError("Patient not found for the supplied patient_id.") from None
    except ApprovalConsultationNotFoundError:
        raise ToolError(
            "Consultation not found for the supplied patient and consultation_id."
        ) from None
    except ApprovalNotPermittedError as exc:
        raise ToolError(
            _NOT_PERMITTED_MESSAGES.get(exc.args[0], "Approval is not permitted.")
        ) from None
    except (ApprovalSaveError, DatabaseConfigurationError, DatabaseConnectionError):
        raise ToolError("Approval recording is temporarily unavailable.") from None


def register_approval_tools(server: MCPServer) -> None:
    """Register approval-creation tools; verification stays in the save/create tools."""

    @server.tool()
    def approve_clinical_note(
        patient_id: str,
        consultation_id: str,
        approving_user_id: str,
        content: dict[str, str | None],
        review_confirmed: bool,
    ) -> dict[str, Any]:
        """Record that the consultation's clinician reviewed and approved this exact
        note content. Returns an approval_id for save_clinical_note; saves nothing.
        """
        patient, consultation, approver = _parse_ids(
            patient_id, consultation_id, approving_user_id
        )
        return _run(
            record_clinical_note_approval,
            patient_id=patient,
            consultation_id=consultation,
            approving_user_id=approver,
            content=content,
            review_confirmed=review_confirmed,
        )

    @server.tool()
    def approve_follow_up_request(
        patient_id: str,
        consultation_id: str,
        approving_user_id: str,
        follow_up_type: str,
        requested_interval_value: int,
        requested_interval_unit: str,
        clinical_reason: str,
        patient_response: str,
        review_confirmed: bool,
    ) -> dict[str, Any]:
        """Record that the consultation's clinician approved this exact follow-up
        request. Returns an approval_id for create_follow_up_request; books nothing.
        """
        patient, consultation, approver = _parse_ids(
            patient_id, consultation_id, approving_user_id
        )
        return _run(
            record_follow_up_approval,
            patient_id=patient,
            consultation_id=consultation,
            approving_user_id=approver,
            follow_up_type=follow_up_type,
            interval_value=requested_interval_value,
            interval_unit=requested_interval_unit,
            clinical_reason=clinical_reason,
            patient_response=patient_response,
            review_confirmed=review_confirmed,
        )

    @server.tool()
    def approve_medication_changes(
        patient_id: str,
        consultation_id: str,
        approving_user_id: str,
        changes: list[dict[str, str | None]],
        review_confirmed: bool,
    ) -> dict[str, Any]:
        """Record that the consultation's clinician approved this exact batch of
        medication changes (new, change, discontinue). Returns an approval_id for
        save_medication_changes; saves nothing and issues no prescription.
        """
        patient, consultation, approver = _parse_ids(
            patient_id, consultation_id, approving_user_id
        )
        return _run(
            record_medication_changes_approval,
            patient_id=patient,
            consultation_id=consultation,
            approving_user_id=approver,
            changes=changes,
            review_confirmed=review_confirmed,
        )
