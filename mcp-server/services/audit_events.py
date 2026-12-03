"""Append-only audit event creation and safe event validation."""

import logging
from collections.abc import Mapping
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from database.connection import (
    DatabaseConfigurationError,
    DatabaseConnectionError,
    get_session_factory,
)

logger = logging.getLogger(__name__)

SERVICE_ACTOR_TYPE = "service"
SERVICE_ACTOR_IDENTIFIER = "clinical-documentation-mcp"
CLAIMED_USER_AUTH_MODE = "development"

_ACTIONS: dict[str, tuple[str, str]] = {
    "clinical_note.approval_verified": ("approval", "success"),
    "clinical_note.persisted": ("clinical_note", "success"),
    "clinical_note.approval_rejected": ("approval", "failure"),
    "clinical_note.save_failed": ("consultation", "failure"),
    "clinical_note.locked": ("consultation", "failure"),
    "consultation.completed": ("consultation", "success"),
    "follow_up.not_needed_recorded": ("consultation", "success"),
    "follow_up.approval_verified": ("approval", "success"),
    "follow_up_request.created": ("follow_up_request", "success"),
    "follow_up.approval_rejected": ("approval", "failure"),
    "follow_up_request.already_scheduled": ("consultation", "failure"),
    "follow_up_request.creation_failed": ("consultation", "failure"),
    "patient_record.read": ("patient", "success"),
    "patient_record.access_denied": ("patient", "failure"),
    "clinical_note.approval_recorded": ("approval", "success"),
    "clinical_note.approval_refused": ("consultation", "failure"),
    "follow_up.approval_recorded": ("approval", "success"),
    "follow_up.approval_refused": ("consultation", "failure"),
    "workflow.started": ("application", "success"),
    "workflow.blocked": ("application", "failure"),
    "workflow.rejected": ("application", "failure"),
    "workflow.medication_rejected": ("application", "success"),
    "medication.approval_recorded": ("approval", "success"),
    "medication.approval_refused": ("consultation", "failure"),
    "medication.approval_verified": ("approval", "success"),
    "medication.changes_persisted": ("approval", "success"),
    "medication.approval_rejected": ("approval", "failure"),
    "medication.change_refused": ("consultation", "failure"),
    "medication.save_failed": ("consultation", "failure"),
    "mcp.tool_invoked": ("mcp_tool", "success"),
    "mcp.tool_failed": ("mcp_tool", "failure"),
    "application.access_denied": ("application", "failure"),
}
PUBLIC_ACTIONS = frozenset(
    {
        "mcp.tool_invoked",
        "mcp.tool_failed",
        "application.access_denied",
        "workflow.started",
        "workflow.blocked",
        "workflow.rejected",
        "workflow.medication_rejected",
    }
)
_SAFE_METADATA_VALUES: dict[str, frozenset[str]] = {
    "workflow_stage": frozenset(
        {
            "approval_verification",
            "clinical_note_persistence",
            "follow_up_request_creation",
            "medication_persistence",
            "patient_record_read",
            "approval_recording",
            "manual_event",
            "follow_up_decision",
        }
    ),
    "status": frozenset(
        {
            "approved",
            "saved",
            "pending_scheduling",
            "failed",
            "rejected",
            "completed",
        }
    ),
    "detail_code": frozenset(
        {
            "approval_rejected",
            "already_scheduled",
            "database_error",
            "access_denied",
            "patient_not_found",
            "review_not_confirmed",
            "approver_not_consultation_clinician",
            "consultation_not_eligible",
            "medication_not_active",
            "note_locked",
            "note_requires_in_progress_visit",
            "arranged_elsewhere",
            "plan_changed",
            "patient_declined",
        }
    ),
    # No real authentication exists yet. Events that involve a user identity claimed
    # by the backend are marked so they are never mistaken for authenticated actions.
    "auth_mode": frozenset({"development"}),
    "workflow_type": frozenset({"note", "follow_up"}),
    "tool_name": frozenset(
        {
            "health_check",
            "get_patient_record",
            "save_clinical_note",
            "approve_clinical_note",
            "approve_follow_up_request",
            "create_follow_up_request",
            "record_audit_event",
            "approve_medication_changes",
            "save_medication_changes",
            "record_follow_up_not_needed",
        }
    ),
}
# Positive integers only (a note version, or how many medication changes of one kind).
_COUNT_KEYS = frozenset({"resource_version", "new_count", "change_count", "discontinue_count"})
_SAFE_METADATA_KEYS = frozenset((*_SAFE_METADATA_VALUES, *_COUNT_KEYS))

_INSERT_AUDIT_EVENT = text(
    """
    INSERT INTO audit_events (
        id, actor_user_id, actor_type, actor_identifier, action,
        record_type, record_id, patient_id, consultation_id, occurred_at,
        outcome, correlation_id, details
    )
    VALUES (
        :event_id, NULL, :actor_type, :actor_identifier, :action,
        :record_type, :record_id, :patient_id, :consultation_id,
        CURRENT_TIMESTAMP, :outcome, :correlation_id, :details
    )
    RETURNING id
    """
).bindparams(bindparam("details", type_=JSONB))


class InvalidAuditEventError(ValueError):
    """Raised when an audit event has unsupported or unsafe fields."""


def _validate_metadata(details: Mapping[str, Any] | None) -> dict[str, str | int]:
    if details is None:
        return {}
    if not isinstance(details, Mapping):
        raise InvalidAuditEventError("details must be an object.")
    if set(details) - _SAFE_METADATA_KEYS:
        raise InvalidAuditEventError(
            "details contains unsupported or sensitive metadata."
        )

    safe_details: dict[str, str | int] = {}
    for key, value in details.items():
        if key in _COUNT_KEYS:
            if (
                isinstance(value, bool)
                or not isinstance(value, int)
                or value < 1
            ):
                raise InvalidAuditEventError(f"{key} must be a positive integer.")
            safe_details[key] = value
            continue
        if not isinstance(value, str) or value not in _SAFE_METADATA_VALUES[key]:
            raise InvalidAuditEventError(
                f"details.{key} has an unsupported value."
            )
        safe_details[key] = value
    return safe_details


def append_audit_event(
    session: Session,
    *,
    action: str,
    record_type: str,
    record_id: UUID,
    outcome: str,
    correlation_id: UUID,
    patient_id: UUID | None = None,
    consultation_id: UUID | None = None,
    details: Mapping[str, Any] | None = None,
) -> UUID:
    """Insert one validated event into the caller's transaction; never commits."""
    if not isinstance(action, str) or action not in _ACTIONS:
        raise InvalidAuditEventError("action is not supported.")
    expected_record_type, expected_outcome = _ACTIONS[action]
    if record_type != expected_record_type:
        raise InvalidAuditEventError("record_type does not match the action.")
    if outcome != expected_outcome:
        raise InvalidAuditEventError("outcome does not match the action.")
    if not isinstance(record_id, UUID):
        raise InvalidAuditEventError("record_id must be a UUID.")
    if not isinstance(correlation_id, UUID):
        raise InvalidAuditEventError("correlation_id must be a UUID.")
    if patient_id is not None and not isinstance(patient_id, UUID):
        raise InvalidAuditEventError("patient_id must be a UUID.")
    if consultation_id is not None and not isinstance(consultation_id, UUID):
        raise InvalidAuditEventError("consultation_id must be a UUID.")
    safe_details = _validate_metadata(details)
    event_id = uuid4()

    session.execute(
        _INSERT_AUDIT_EVENT,
        {
            "event_id": event_id,
            "actor_type": SERVICE_ACTOR_TYPE,
            "actor_identifier": SERVICE_ACTOR_IDENTIFIER,
            "action": action,
            "record_type": record_type,
            "record_id": record_id,
            "patient_id": patient_id,
            "consultation_id": consultation_id,
            "outcome": outcome,
            "correlation_id": correlation_id,
            "details": safe_details,
        },
    )
    return event_id


def record_failure_after_rollback(
    *,
    action: str,
    record_type: str,
    record_id: UUID,
    correlation_id: UUID,
    detail_code: str,
    workflow_stage: str = "approval_verification",
    patient_id: UUID | None = None,
    consultation_id: UUID | None = None,
    auth_mode: str | None = None,
) -> None:
    """Best-effort failure audit in a new transaction, after a write rolled back."""
    try:
        with get_session_factory().begin() as session:
            append_audit_event(
                session,
                action=action,
                record_type=record_type,
                record_id=record_id,
                outcome="failure",
                correlation_id=correlation_id,
                patient_id=patient_id,
                consultation_id=consultation_id,
                details={
                    "workflow_stage": workflow_stage,
                    "detail_code": detail_code,
                    **({"auth_mode": auth_mode} if auth_mode else {}),
                },
            )
    except (
        DatabaseConfigurationError,
        DatabaseConnectionError,
        SQLAlchemyError,
        InvalidAuditEventError,
    ):
        logger.error("Could not persist a failure audit event.")
