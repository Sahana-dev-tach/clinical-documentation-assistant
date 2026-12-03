"""Approval-gated clinical note persistence using the existing PostgreSQL schema."""

import hashlib
import json
import logging
from collections.abc import Mapping
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from services.audit_events import append_audit_event, record_failure_after_rollback
from database.connection import (
    DatabaseConfigurationError,
    DatabaseConnectionError,
    get_session_factory,
)

logger = logging.getLogger(__name__)

NOTE_SECTIONS = (
    "presenting_complaint",
    "history_of_presenting_complaint",
    "relevant_medical_history",
    "current_medications",
    "allergies",
    "examination_findings",
    "assessment",
    "management_plan",
    "follow_up_plan",
)

_PATIENT_QUERY = text("SELECT id FROM patients WHERE id = :patient_id")
_CONSULTATION_QUERY = text(
    """
    SELECT id, patient_id, clinician_id
    FROM consultations
    WHERE id = :consultation_id AND patient_id = :patient_id
    FOR UPDATE
    """
)
_APPROVAL_QUERY = text(
    """
    SELECT id, consultation_id, approving_user_id, decision, purpose,
           approved_content_hash, approved_version, clinical_note_id, consumed_at
    FROM approvals
    WHERE id = :approval_id
    FOR UPDATE
    """
)
_NEXT_VERSION_QUERY = text(
    """
    SELECT COALESCE(MAX(version), 0) + 1
    FROM clinical_notes
    WHERE consultation_id = :consultation_id
    """
)
_INSERT_NOTE_QUERY = text(
    """
    INSERT INTO clinical_notes (id, consultation_id, author_id, version, content)
    VALUES (:note_id, :consultation_id, :author_id, :version, :content)
    RETURNING id
    """
)
# Signing the note completes an in-progress visit, in the same transaction.
_COMPLETE_CONSULTATION_QUERY = text(
    """
    UPDATE consultations
    SET status = 'completed',
        ended_at = COALESCE(ended_at, CURRENT_TIMESTAMP),
        updated_at = CURRENT_TIMESTAMP
    WHERE id = :consultation_id AND status = 'in_progress'
    """
)
_CONSUME_APPROVAL_QUERY = text(
    """
    UPDATE approvals
    SET clinical_note_id = :note_id, consumed_at = CURRENT_TIMESTAMP
    WHERE id = :approval_id
      AND clinical_note_id IS NULL
      AND consumed_at IS NULL
    """
)


class InvalidClinicalNoteError(ValueError):
    """Raised when the note sections are not valid or contain no information."""


class NotePatientNotFoundError(LookupError):
    """Raised when the supplied patient UUID does not exist."""


class NoteConsultationNotFoundError(LookupError):
    """Raised when the consultation is missing or belongs to another patient."""


class ApprovalVerificationError(ValueError):
    """Raised when approval is absent, invalid, mismatched, or already used."""


class ClinicalNoteSaveError(RuntimeError):
    """Raised when the note cannot be saved safely."""


class ConsultationNoteLockedError(PermissionError):
    """Raised when the consultation already has a signed note.

    A signed note is final: it is never replaced by a second version. Later corrections
    will be recorded as separate addenda (not implemented yet).
    """


def serialize_note_content(content: Mapping[str, Any]) -> tuple[str, str]:
    """Validate sections and return canonical JSON plus its SHA-256 digest."""
    if not isinstance(content, Mapping):
        raise InvalidClinicalNoteError("content must be an object of note sections.")

    if set(content) - set(NOTE_SECTIONS):
        raise InvalidClinicalNoteError("content contains an unsupported note section.")

    normalized: dict[str, str | None] = {}
    for section in NOTE_SECTIONS:
        value = content.get(section)
        if value is not None and not isinstance(value, str):
            raise InvalidClinicalNoteError(
                f"{section} must be a string or null."
            )
        normalized[section] = value

    if not any(value is not None and value.strip() for value in normalized.values()):
        raise InvalidClinicalNoteError("content must include at least one non-empty section.")

    serialized = json.dumps(
        normalized,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    return serialized, digest


def _consume_approval(
    session: Session,
    *,
    approval_id: UUID,
    note_id: UUID,
) -> None:
    result = session.execute(
        _CONSUME_APPROVAL_QUERY,
        {"approval_id": approval_id, "note_id": note_id},
    )
    if result.rowcount != 1:
        raise ApprovalVerificationError(
            "Approval has already been consumed or is no longer available."
        )


def save_clinical_note(
    *,
    patient_id: UUID,
    consultation_id: UUID,
    approval_id: UUID,
    content: Mapping[str, Any],
) -> dict[str, str | int | bool]:
    """Save a note only when a clinician's unused approval matches its exact content."""
    serialized_content, content_hash = serialize_note_content(content)
    correlation_id = uuid4()

    try:
        with get_session_factory().begin() as session:
            patient = session.execute(
                _PATIENT_QUERY,
                {"patient_id": patient_id},
            ).one_or_none()
            if patient is None:
                raise NotePatientNotFoundError("Patient not found.")

            consultation = session.execute(
                _CONSULTATION_QUERY,
                {
                    "consultation_id": consultation_id,
                    "patient_id": patient_id,
                },
            ).mappings().one_or_none()
            if consultation is None:
                raise NoteConsultationNotFoundError(
                    "Consultation not found for the supplied patient."
                )

            approval = session.execute(
                _APPROVAL_QUERY,
                {"approval_id": approval_id},
            ).mappings().one_or_none()
            if approval is None:
                raise ApprovalVerificationError("Approval not found.")
            if approval["purpose"] != "clinical_note":
                raise ApprovalVerificationError(
                    "This approval is not for a clinical note."
                )
            if approval["decision"] != "approved":
                raise ApprovalVerificationError(
                    "The approval decision is not approved."
                )
            if (
                approval["clinical_note_id"] is not None
                or approval["consumed_at"] is not None
            ):
                raise ApprovalVerificationError(
                    "Approval has already been consumed."
                )
            if (
                approval["consultation_id"] != consultation_id
                or approval["approving_user_id"] != consultation["clinician_id"]
            ):
                raise ApprovalVerificationError(
                    "Approval does not belong to this consultation's clinician."
                )

            # The consultation row is locked (FOR UPDATE) above, so two concurrent saves
            # cannot both see "no note yet".
            version = session.execute(
                _NEXT_VERSION_QUERY,
                {"consultation_id": consultation_id},
            ).scalar_one()
            if version > 1:
                raise ConsultationNoteLockedError(
                    "This consultation already has a signed clinical note."
                )
            if (
                approval["approved_content_hash"] != content_hash
                or approval["approved_version"] != version
            ):
                raise ApprovalVerificationError(
                    "Approval does not match this note content and version."
                )

            append_audit_event(
                session,
                action="clinical_note.approval_verified",
                record_type="approval",
                record_id=approval_id,
                outcome="success",
                correlation_id=correlation_id,
                patient_id=patient_id,
                consultation_id=consultation_id,
                details={
                    "workflow_stage": "approval_verification",
                    "status": "approved",
                },
            )
            note_id = uuid4()
            session.execute(
                _INSERT_NOTE_QUERY,
                {
                    "note_id": note_id,
                    "consultation_id": consultation_id,
                    "author_id": consultation["clinician_id"],
                    "version": version,
                    "content": serialized_content,
                },
            )
            _consume_approval(
                session,
                approval_id=approval_id,
                note_id=note_id,
            )
            append_audit_event(
                session,
                action="clinical_note.persisted",
                record_type="clinical_note",
                record_id=note_id,
                outcome="success",
                correlation_id=correlation_id,
                patient_id=patient_id,
                consultation_id=consultation_id,
                details={
                    "workflow_stage": "clinical_note_persistence",
                    "status": "saved",
                    "resource_version": version,
                },
            )
            completed = session.execute(
                _COMPLETE_CONSULTATION_QUERY, {"consultation_id": consultation_id}
            ).rowcount == 1
            if completed:
                append_audit_event(
                    session,
                    action="consultation.completed",
                    record_type="consultation",
                    record_id=consultation_id,
                    outcome="success",
                    correlation_id=correlation_id,
                    patient_id=patient_id,
                    consultation_id=consultation_id,
                    details={
                        "workflow_stage": "clinical_note_persistence",
                        "status": "completed",
                    },
                )
    except ApprovalVerificationError:
        record_failure_after_rollback(
            action="clinical_note.approval_rejected",
            record_type="approval",
            record_id=approval_id,
            correlation_id=correlation_id,
            detail_code="approval_rejected",
            patient_id=patient_id,
            consultation_id=consultation_id,
        )
        raise
    except ConsultationNoteLockedError:
        record_failure_after_rollback(
            action="clinical_note.locked",
            record_type="consultation",
            record_id=consultation_id,
            correlation_id=correlation_id,
            detail_code="note_locked",
            workflow_stage="clinical_note_persistence",
            patient_id=patient_id,
            consultation_id=consultation_id,
        )
        raise
    except (
        NotePatientNotFoundError,
        NoteConsultationNotFoundError,
    ):
        raise
    except (DatabaseConfigurationError, DatabaseConnectionError):
        raise
    except SQLAlchemyError:
        logger.error("Clinical note database transaction failed.")
        record_failure_after_rollback(
            action="clinical_note.save_failed",
            record_type="consultation",
            record_id=consultation_id,
            correlation_id=correlation_id,
            detail_code="database_error",
            workflow_stage="clinical_note_persistence",
            patient_id=patient_id,
            consultation_id=consultation_id,
        )
        raise ClinicalNoteSaveError(
            "Clinical note could not be saved because the database is unavailable."
        ) from None

    return {
        "status": "saved",
        "note_id": str(note_id),
        "version": version,
        "approval_consumed": True,
        "consultation_status": "completed",
    }
