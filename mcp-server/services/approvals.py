"""Record a clinician's approval of exact content after review.

Approvals are bound to a SHA-256 hash computed here with the same serializers that
``save_clinical_note`` and ``create_follow_up_request`` use, so verification and
consumption remain solely in those existing services. This module only creates the
approval row and its audit event.
"""

import logging
from collections.abc import Mapping
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from database.connection import (
    DatabaseConfigurationError,
    DatabaseConnectionError,
    get_session_factory,
)
from services.audit_events import (
    CLAIMED_USER_AUTH_MODE,
    append_audit_event,
    record_failure_after_rollback,
)
from services.clinical_notes import serialize_note_content
from services.follow_up_requests import serialize_follow_up_request
from services.medication_changes import serialize_medication_changes

logger = logging.getLogger(__name__)

ELIGIBLE_CONSULTATION_STATUSES = frozenset({"in_progress", "completed"})

_PATIENT_QUERY = text("SELECT id FROM patients WHERE id = :patient_id")
_CONSULTATION_QUERY = text(
    """
    SELECT id, clinician_id, status
    FROM consultations
    WHERE id = :consultation_id AND patient_id = :patient_id
    FOR UPDATE
    """
)
_NEXT_NOTE_VERSION_QUERY = text(
    """
    SELECT COALESCE(MAX(version), 0) + 1
    FROM clinical_notes
    WHERE consultation_id = :consultation_id
    """
)
_INSERT_APPROVAL_QUERY = text(
    """
    INSERT INTO approvals (
        id, consultation_id, approving_user_id, decision, purpose,
        approved_content_hash, approved_version, decided_at
    )
    VALUES (
        :approval_id, :consultation_id, :approving_user_id, 'approved', :purpose,
        :content_hash, :approved_version, CURRENT_TIMESTAMP
    )
    """
)


class ApprovalRequestError(ValueError):
    """Raised when the approval request itself is not acceptable."""


class ApprovalPatientNotFoundError(LookupError):
    """Raised when the patient does not exist."""


class ApprovalConsultationNotFoundError(LookupError):
    """Raised when the consultation is missing or belongs to another patient."""


class ApprovalNotPermittedError(PermissionError):
    """Raised when the approver may not approve content for this consultation."""


class ApprovalSaveError(RuntimeError):
    """Raised when the approval cannot be stored safely."""


_PURPOSE_ACTIONS = {
    "clinical_note": ("clinical_note.approval_recorded", "clinical_note.approval_refused"),
    "follow_up_request": ("follow_up.approval_recorded", "follow_up.approval_refused"),
    "medication_changes": ("medication.approval_recorded", "medication.approval_refused"),
}


def _require_review_confirmed(review_confirmed: Any) -> None:
    if review_confirmed is not True:
        raise ApprovalRequestError(
            "review_confirmed must be true: the clinician must confirm the exact content."
        )


def _record_approval(
    *,
    purpose: str,
    patient_id: UUID,
    consultation_id: UUID,
    approving_user_id: UUID,
    content_hash: str,
) -> dict[str, Any]:
    recorded_action, refused_action = _PURPOSE_ACTIONS[purpose]
    correlation_id = uuid4()
    approval_id = uuid4()
    approved_version: int | None = None
    try:
        with get_session_factory().begin() as session:
            consultation_status = _check_consultation(
                session,
                patient_id=patient_id,
                consultation_id=consultation_id,
                approving_user_id=approving_user_id,
            )
            if purpose == "clinical_note":
                approved_version = session.execute(
                    _NEXT_NOTE_VERSION_QUERY, {"consultation_id": consultation_id}
                ).scalar_one()
                if approved_version > 1:
                    # A signed note is final; save_clinical_note enforces this too.
                    raise ApprovalNotPermittedError("note_locked")
                if consultation_status != "in_progress":
                    # "completed" is reached only by signing the note.
                    raise ApprovalNotPermittedError("note_requires_in_progress_visit")
            session.execute(
                _INSERT_APPROVAL_QUERY,
                {
                    "approval_id": approval_id,
                    "consultation_id": consultation_id,
                    "approving_user_id": approving_user_id,
                    "purpose": purpose,
                    "content_hash": content_hash,
                    "approved_version": approved_version,
                },
            )
            details: dict[str, str | int] = {
                "workflow_stage": "approval_recording",
                "status": "approved",
                "auth_mode": CLAIMED_USER_AUTH_MODE,
            }
            if approved_version is not None:
                details["resource_version"] = approved_version
            append_audit_event(
                session,
                action=recorded_action,
                record_type="approval",
                record_id=approval_id,
                outcome="success",
                correlation_id=correlation_id,
                patient_id=patient_id,
                consultation_id=consultation_id,
                details=details,
            )
    except ApprovalNotPermittedError as exc:
        record_failure_after_rollback(
            action=refused_action,
            record_type="consultation",
            record_id=consultation_id,
            correlation_id=correlation_id,
            detail_code=exc.args[0],
            workflow_stage="approval_recording",
            patient_id=patient_id,
            consultation_id=consultation_id,
            auth_mode=CLAIMED_USER_AUTH_MODE,
        )
        raise
    except (ApprovalPatientNotFoundError, ApprovalConsultationNotFoundError):
        raise
    except (DatabaseConfigurationError, DatabaseConnectionError):
        raise
    except SQLAlchemyError:
        logger.error("Approval database transaction failed.")
        raise ApprovalSaveError(
            "Approval could not be recorded because the database is unavailable."
        ) from None

    return {
        "status": "approved",
        "approval_id": str(approval_id),
        "purpose": purpose,
        "approved_version": approved_version,
        "content_hash": content_hash,
    }


def _check_consultation(
    session: Session,
    *,
    patient_id: UUID,
    consultation_id: UUID,
    approving_user_id: UUID,
) -> str:
    """Check the consultation and approver; return the consultation's status."""
    if session.execute(_PATIENT_QUERY, {"patient_id": patient_id}).one_or_none() is None:
        raise ApprovalPatientNotFoundError("Patient not found.")
    consultation = session.execute(
        _CONSULTATION_QUERY,
        {"consultation_id": consultation_id, "patient_id": patient_id},
    ).mappings().one_or_none()
    if consultation is None:
        raise ApprovalConsultationNotFoundError(
            "Consultation not found for the supplied patient."
        )
    # The first argument is a fixed audit detail code, never free text.
    if consultation["clinician_id"] != approving_user_id:
        raise ApprovalNotPermittedError("approver_not_consultation_clinician")
    if consultation["status"] not in ELIGIBLE_CONSULTATION_STATUSES:
        raise ApprovalNotPermittedError("consultation_not_eligible")
    return consultation["status"]


def record_clinical_note_approval(
    *,
    patient_id: UUID,
    consultation_id: UUID,
    approving_user_id: UUID,
    content: Mapping[str, Any],
    review_confirmed: Any,
) -> dict[str, Any]:
    """Approve exact note content for the consultation's next note version."""
    _require_review_confirmed(review_confirmed)
    _, content_hash = serialize_note_content(content)
    return _record_approval(
        purpose="clinical_note",
        patient_id=patient_id,
        consultation_id=consultation_id,
        approving_user_id=approving_user_id,
        content_hash=content_hash,
    )


def record_follow_up_approval(
    *,
    patient_id: UUID,
    consultation_id: UUID,
    approving_user_id: UUID,
    follow_up_type: str,
    interval_value: int,
    interval_unit: str,
    clinical_reason: str,
    patient_response: str,
    review_confirmed: Any,
) -> dict[str, Any]:
    """Approve one exact follow-up request; this never schedules an appointment."""
    _require_review_confirmed(review_confirmed)
    _, content_hash = serialize_follow_up_request(
        patient_id=patient_id,
        consultation_id=consultation_id,
        follow_up_type=follow_up_type,
        interval_value=interval_value,
        interval_unit=interval_unit,
        clinical_reason=clinical_reason,
        patient_response=patient_response,
    )
    return _record_approval(
        purpose="follow_up_request",
        patient_id=patient_id,
        consultation_id=consultation_id,
        approving_user_id=approving_user_id,
        content_hash=content_hash,
    )


def record_medication_changes_approval(
    *,
    patient_id: UUID,
    consultation_id: UUID,
    approving_user_id: UUID,
    changes: Any,
    review_confirmed: Any,
) -> dict[str, Any]:
    """Approve one exact batch of medication changes; this issues no prescription."""
    _require_review_confirmed(review_confirmed)
    _, content_hash = serialize_medication_changes(
        patient_id=patient_id, consultation_id=consultation_id, changes=changes
    )
    return _record_approval(
        purpose="medication_changes",
        patient_id=patient_id,
        consultation_id=consultation_id,
        approving_user_id=approving_user_id,
        content_hash=content_hash,
    )
