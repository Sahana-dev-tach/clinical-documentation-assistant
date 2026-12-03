"""Record a clinician's decision that a signed note's follow-up plan needs no request.

When a signed note contains a follow-up plan, the clinician must either create a
follow-up request (``create_follow_up_request``) or record here that none is needed,
with a fixed reason code. The decision is stored on the consultation and audited.
"""

import logging
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from database.connection import (
    DatabaseConfigurationError,
    DatabaseConnectionError,
    get_session_factory,
)
from services.audit_events import CLAIMED_USER_AUTH_MODE, append_audit_event

logger = logging.getLogger(__name__)

NOT_NEEDED_REASONS = frozenset({"arranged_elsewhere", "plan_changed", "patient_declined"})

_CONSULTATION_QUERY = text(
    """
    SELECT id, clinician_id, status, follow_up_not_needed_reason
    FROM consultations
    WHERE id = :consultation_id AND patient_id = :patient_id
    FOR UPDATE
    """
)
_SIGNED_NOTE_QUERY = text(
    "SELECT 1 FROM clinical_notes WHERE consultation_id = :consultation_id LIMIT 1"
)
# A rejected or cancelled request does not count as a follow-up being arranged.
_ACTIVE_FOLLOW_UP_QUERY = text(
    """
    SELECT 1 FROM follow_up_requests
    WHERE consultation_id = :consultation_id AND status NOT IN ('rejected', 'cancelled')
    LIMIT 1
    """
)
_RECORD_QUERY = text(
    """
    UPDATE consultations
    SET follow_up_not_needed_reason = :reason,
        follow_up_not_needed_at = CURRENT_TIMESTAMP,
        updated_at = CURRENT_TIMESTAMP
    WHERE id = :consultation_id
    """
)


class FollowUpDecisionError(ValueError):
    """Raised when the decision cannot be recorded; the message is safe to show."""


class FollowUpDecisionConsultationNotFoundError(LookupError):
    """Raised when the consultation is missing or belongs to another patient."""


class FollowUpDecisionSaveError(RuntimeError):
    """Raised when the decision cannot be stored safely."""


def record_follow_up_not_needed(
    *,
    patient_id: UUID,
    consultation_id: UUID,
    clinician_user_id: UUID,
    reason: str,
) -> dict[str, Any]:
    """Store that no follow-up request is needed, after checking it is allowed."""
    if reason not in NOT_NEEDED_REASONS:
        raise FollowUpDecisionError(
            "reason must be one of: arranged_elsewhere, plan_changed, patient_declined."
        )
    correlation_id = uuid4()
    params = {"consultation_id": consultation_id, "patient_id": patient_id}
    try:
        with get_session_factory().begin() as session:
            consultation = session.execute(_CONSULTATION_QUERY, params).mappings().one_or_none()
            if consultation is None:
                raise FollowUpDecisionConsultationNotFoundError(
                    "Consultation not found for the supplied patient."
                )
            if consultation["clinician_id"] != clinician_user_id:
                raise FollowUpDecisionError(
                    "Only the consultation's clinician may record this decision."
                )
            if session.execute(_SIGNED_NOTE_QUERY, params).first() is None:
                raise FollowUpDecisionError(
                    "The consultation has no signed note, so there is no follow-up plan to decide on."
                )
            if consultation["follow_up_not_needed_reason"] is not None:
                raise FollowUpDecisionError(
                    "A follow-up decision has already been recorded for this consultation."
                )
            if session.execute(_ACTIVE_FOLLOW_UP_QUERY, params).first() is not None:
                raise FollowUpDecisionError(
                    "This consultation already has a follow-up request."
                )
            session.execute(_RECORD_QUERY, {**params, "reason": reason})
            append_audit_event(
                session,
                action="follow_up.not_needed_recorded",
                record_type="consultation",
                record_id=consultation_id,
                outcome="success",
                correlation_id=correlation_id,
                patient_id=patient_id,
                consultation_id=consultation_id,
                details={
                    "workflow_stage": "follow_up_decision",
                    "detail_code": reason,
                    "auth_mode": CLAIMED_USER_AUTH_MODE,
                },
            )
    except (FollowUpDecisionError, FollowUpDecisionConsultationNotFoundError):
        raise
    except (DatabaseConfigurationError, DatabaseConnectionError):
        raise
    except SQLAlchemyError:
        logger.error("Follow-up decision database transaction failed.")
        raise FollowUpDecisionSaveError(
            "The follow-up decision could not be recorded because the database is unavailable."
        ) from None

    return {"status": "recorded", "follow_up_not_needed_reason": reason}
