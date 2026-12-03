"""Approval-gated follow-up requests using the existing PostgreSQL schema."""

import hashlib
import json
import logging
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

INTERVAL_UNITS = frozenset({"days", "weeks", "months", "years"})
PATIENT_RESPONSES = frozenset({"accepted", "declined", "not_documented"})
_MAX_INTEGER = 2_147_483_647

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
           approved_content_hash, approved_version, clinical_note_id,
           follow_up_request_id, consumed_at
    FROM approvals
    WHERE id = :approval_id
    FOR UPDATE
    """
)
_SCHEDULED_REQUEST_QUERY = text(
    """
    SELECT id
    FROM follow_up_requests
    WHERE consultation_id = :consultation_id AND status = 'scheduled'
    LIMIT 1
    """
)
_INSERT_REQUEST_QUERY = text(
    """
    INSERT INTO follow_up_requests (
        id, consultation_id, requested_by_user_id, description,
        follow_up_type, requested_interval_value, requested_interval_unit,
        patient_response, status, scheduled_for
    )
    VALUES (
        :request_id, :consultation_id, :requested_by_user_id, :description,
        :follow_up_type, :interval_value, :interval_unit,
        'accepted', 'pending_scheduling', NULL
    )
    """
)
_CONSUME_APPROVAL_QUERY = text(
    """
    UPDATE approvals
    SET follow_up_request_id = :request_id, consumed_at = CURRENT_TIMESTAMP
    WHERE id = :approval_id
      AND purpose = 'follow_up_request'
      AND clinical_note_id IS NULL
      AND follow_up_request_id IS NULL
      AND consumed_at IS NULL
    """
)


class InvalidFollowUpRequestError(ValueError):
    """Raised when a follow-up request is incomplete or invalid."""


class PatientNotFoundError(LookupError):
    """Raised when the supplied patient UUID does not exist."""


class ConsultationNotFoundError(LookupError):
    """Raised when the consultation is missing or belongs to another patient."""


class FollowUpApprovalError(ValueError):
    """Raised when the supplied approval is missing, invalid, or already used."""


class FollowUpAlreadyScheduledError(ValueError):
    """Raised when this consultation already has a scheduled follow-up."""


class FollowUpRequestSaveError(RuntimeError):
    """Raised when the follow-up request cannot be saved safely."""


def serialize_follow_up_request(
    *,
    patient_id: UUID,
    consultation_id: UUID,
    follow_up_type: str,
    interval_value: int,
    interval_unit: str,
    clinical_reason: str,
    patient_response: str,
) -> tuple[dict[str, str | int], str]:
    if not isinstance(follow_up_type, str):
        raise InvalidFollowUpRequestError("follow_up_type must be text.")
    normalized_type = follow_up_type.strip()
    if not normalized_type or len(normalized_type) > 80:
        raise InvalidFollowUpRequestError(
            "follow_up_type must contain 1 to 80 characters."
        )

    if isinstance(interval_value, bool) or not isinstance(interval_value, int):
        raise InvalidFollowUpRequestError(
            "requested_interval_value must be a positive integer."
        )
    if not 1 <= interval_value <= _MAX_INTEGER:
        raise InvalidFollowUpRequestError(
            "requested_interval_value must be a positive integer."
        )
    if not isinstance(interval_unit, str) or interval_unit not in INTERVAL_UNITS:
        raise InvalidFollowUpRequestError(
            "requested_interval_unit must be days, weeks, months, or years."
        )

    if not isinstance(clinical_reason, str):
        raise InvalidFollowUpRequestError("clinical_reason must be text.")
    normalized_reason = clinical_reason.strip()
    if not normalized_reason or len(normalized_reason) > 2000:
        raise InvalidFollowUpRequestError(
            "clinical_reason must contain 1 to 2000 characters."
        )

    if (
        not isinstance(patient_response, str)
        or patient_response not in PATIENT_RESPONSES
    ):
        raise InvalidFollowUpRequestError(
            "patient_response must be accepted, declined, or not_documented."
        )
    if patient_response != "accepted":
        raise InvalidFollowUpRequestError(
            "A follow-up request requires explicit patient acceptance."
        )

    payload: dict[str, str | int] = {
        "patient_id": str(patient_id),
        "consultation_id": str(consultation_id),
        "follow_up_type": normalized_type,
        "requested_interval_value": interval_value,
        "requested_interval_unit": interval_unit,
        "clinical_reason": normalized_reason,
        "patient_response": patient_response,
    }
    canonical = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return payload, hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _consume_approval(
    session: Session,
    *,
    approval_id: UUID,
    request_id: UUID,
) -> None:
    result = session.execute(
        _CONSUME_APPROVAL_QUERY,
        {"approval_id": approval_id, "request_id": request_id},
    )
    if result.rowcount != 1:
        raise FollowUpApprovalError(
            "Approval has already been consumed or is no longer available."
        )


def create_follow_up_request(
    *,
    patient_id: UUID,
    consultation_id: UUID,
    follow_up_type: str,
    interval_value: int,
    interval_unit: str,
    clinical_reason: str,
    patient_response: str,
    approval_id: UUID,
) -> dict[str, Any]:
    """Create an unscheduled request only after checking a matching clinician approval."""
    payload, content_hash = serialize_follow_up_request(
        patient_id=patient_id,
        consultation_id=consultation_id,
        follow_up_type=follow_up_type,
        interval_value=interval_value,
        interval_unit=interval_unit,
        clinical_reason=clinical_reason,
        patient_response=patient_response,
    )
    correlation_id = uuid4()

    try:
        with get_session_factory().begin() as session:
            patient = session.execute(
                _PATIENT_QUERY,
                {"patient_id": patient_id},
            ).one_or_none()
            if patient is None:
                raise PatientNotFoundError("Patient not found.")

            consultation = session.execute(
                _CONSULTATION_QUERY,
                {
                    "consultation_id": consultation_id,
                    "patient_id": patient_id,
                },
            ).mappings().one_or_none()
            if consultation is None:
                raise ConsultationNotFoundError(
                    "Consultation not found for the supplied patient."
                )

            approval = session.execute(
                _APPROVAL_QUERY,
                {"approval_id": approval_id},
            ).mappings().one_or_none()
            if approval is None:
                raise FollowUpApprovalError("Approval not found.")
            if approval["purpose"] != "follow_up_request":
                raise FollowUpApprovalError(
                    "This approval is not for follow-up request creation."
                )
            if approval["decision"] != "approved":
                raise FollowUpApprovalError(
                    "The follow-up approval decision is not approved."
                )
            if (
                approval["clinical_note_id"] is not None
                or approval["follow_up_request_id"] is not None
                or approval["consumed_at"] is not None
            ):
                raise FollowUpApprovalError(
                    "Approval has already been consumed."
                )
            if (
                approval["consultation_id"] != consultation_id
                or approval["approving_user_id"] != consultation["clinician_id"]
            ):
                raise FollowUpApprovalError(
                    "Approval does not belong to this consultation's clinician."
                )
            if approval["approved_version"] is not None:
                raise FollowUpApprovalError(
                    "Follow-up approval has an invalid note-version scope."
                )
            if approval["approved_content_hash"] != content_hash:
                raise FollowUpApprovalError(
                    "Approval does not match this follow-up request."
                )

            append_audit_event(
                session,
                action="follow_up.approval_verified",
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
            scheduled_request = session.execute(
                _SCHEDULED_REQUEST_QUERY,
                {"consultation_id": consultation_id},
            ).one_or_none()
            if scheduled_request is not None:
                raise FollowUpAlreadyScheduledError(
                    "A follow-up is already scheduled for this consultation."
                )

            request_id = uuid4()
            session.execute(
                _INSERT_REQUEST_QUERY,
                {
                    "request_id": request_id,
                    "consultation_id": consultation_id,
                    "requested_by_user_id": consultation["clinician_id"],
                    "description": payload["clinical_reason"],
                    "follow_up_type": payload["follow_up_type"],
                    "interval_value": payload["requested_interval_value"],
                    "interval_unit": payload["requested_interval_unit"],
                },
            )
            _consume_approval(
                session,
                approval_id=approval_id,
                request_id=request_id,
            )
            append_audit_event(
                session,
                action="follow_up_request.created",
                record_type="follow_up_request",
                record_id=request_id,
                outcome="success",
                correlation_id=correlation_id,
                patient_id=patient_id,
                consultation_id=consultation_id,
                details={
                    "workflow_stage": "follow_up_request_creation",
                    "status": "pending_scheduling",
                },
            )
    except FollowUpApprovalError:
        record_failure_after_rollback(
            action="follow_up.approval_rejected",
            record_type="approval",
            record_id=approval_id,
            correlation_id=correlation_id,
            detail_code="approval_rejected",
            patient_id=patient_id,
            consultation_id=consultation_id,
        )
        raise
    except FollowUpAlreadyScheduledError:
        record_failure_after_rollback(
            action="follow_up_request.already_scheduled",
            record_type="consultation",
            record_id=consultation_id,
            correlation_id=correlation_id,
            detail_code="already_scheduled",
            workflow_stage="follow_up_request_creation",
            patient_id=patient_id,
            consultation_id=consultation_id,
        )
        raise
    except (
        PatientNotFoundError,
        ConsultationNotFoundError,
    ):
        raise
    except (DatabaseConfigurationError, DatabaseConnectionError):
        raise
    except SQLAlchemyError:
        logger.error("Follow-up request database transaction failed.")
        record_failure_after_rollback(
            action="follow_up_request.creation_failed",
            record_type="consultation",
            record_id=consultation_id,
            correlation_id=correlation_id,
            detail_code="database_error",
            workflow_stage="follow_up_request_creation",
            patient_id=patient_id,
            consultation_id=consultation_id,
        )
        raise FollowUpRequestSaveError(
            "Follow-up request could not be saved because the database is unavailable."
        ) from None

    return {
        "status": "pending_scheduling",
        "request_id": str(request_id),
        "appointment_confirmed": False,
        "requested_interval": {
            "value": payload["requested_interval_value"],
            "unit": payload["requested_interval_unit"],
        },
        "approval_consumed": True,
    }
