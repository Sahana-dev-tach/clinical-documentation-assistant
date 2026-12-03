"""Approval-gated persistence of clinician-approved medication changes.

One approval covers one exact batch of changes for one consultation. The batch is
serialised canonically and hashed with SHA-256, exactly like clinical notes and
follow-up requests; ``approve_medication_changes`` stores the hash and
``save_medication_changes`` verifies it, applies every change, consumes the approval,
and writes the audit event in one transaction.

Actions:
- ``new``: insert a ``current`` medication row.
- ``change``: mark the existing row ``historical`` and insert a ``current`` row that
  references it (``replaces_medication_id``). Nothing is overwritten.
- ``discontinue``: mark the existing row ``historical``.

This records documentation only. It is not e-prescribing: nothing is sent to a
pharmacy and no prescription is issued.
"""

import hashlib
import json
import logging
from collections.abc import Mapping, Sequence
from datetime import date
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
from services.audit_events import append_audit_event, record_failure_after_rollback

logger = logging.getLogger(__name__)

ACTIONS = ("new", "change", "discontinue")
MAX_CHANGES = 20
_TEXT_FIELDS = {"name": 240, "strength": 120, "dose": 120, "route": 120,
                "frequency": 500, "duration": 120}
_DATE_FIELDS = ("start_date", "end_date")
_FIELDS = ("action", "medication_id", *_TEXT_FIELDS, *_DATE_FIELDS)

_PATIENT_QUERY = text("SELECT id FROM patients WHERE id = :patient_id")
_CONSULTATION_QUERY = text(
    """
    SELECT id, clinician_id
    FROM consultations
    WHERE id = :consultation_id AND patient_id = :patient_id
    FOR UPDATE
    """
)
_APPROVAL_QUERY = text(
    """
    SELECT id, consultation_id, approving_user_id, decision, purpose,
           approved_content_hash, consumed_at
    FROM approvals
    WHERE id = :approval_id
    FOR UPDATE
    """
)
_MEDICATION_QUERY = text(
    """
    SELECT id, name, status
    FROM medications
    WHERE id = :medication_id AND patient_id = :patient_id
    FOR UPDATE
    """
)
_END_MEDICATION_QUERY = text(
    """
    UPDATE medications
    SET status = 'historical', ended_in_consultation_id = :consultation_id,
        ended_on = COALESCE(:ended_on, ended_on), updated_at = CURRENT_TIMESTAMP
    WHERE id = :medication_id AND status IN ('current', 'unknown')
    """
)
_INSERT_MEDICATION_QUERY = text(
    """
    INSERT INTO medications (
        id, patient_id, name, strength, dose, route, frequency, duration, status,
        started_on, ended_on, consultation_id, prescribed_by_user_id, approval_id,
        replaces_medication_id
    )
    VALUES (
        :id, :patient_id, :name, :strength, :dose, :route, :frequency, :duration,
        'current', :started_on, :ended_on, :consultation_id, :prescribed_by_user_id,
        :approval_id, :replaces_medication_id
    )
    """
)
_CONSUME_APPROVAL_QUERY = text(
    """
    UPDATE approvals
    SET consumed_at = CURRENT_TIMESTAMP
    WHERE id = :approval_id AND consumed_at IS NULL
    """
)


class InvalidMedicationChangeError(ValueError):
    """The batch of changes is malformed or incomplete."""


class MedicationPatientNotFoundError(LookupError):
    """The patient does not exist."""


class MedicationConsultationNotFoundError(LookupError):
    """The consultation is missing or belongs to another patient."""


class MedicationApprovalError(ValueError):
    """The approval is absent, mismatched, or already used."""


class MedicationNotActiveError(ValueError):
    """A change or discontinuation targets a medication that is not active for the patient."""


class MedicationSaveError(RuntimeError):
    """The changes could not be saved safely."""


def _normalise(index: int, change: Any) -> dict[str, Any]:
    where = f"changes[{index}]"
    if not isinstance(change, Mapping) or set(change) - set(_FIELDS):
        raise InvalidMedicationChangeError(f"{where} has unsupported fields.")
    item: dict[str, Any] = {field: change.get(field) for field in _FIELDS}
    if item["action"] not in ACTIONS:
        raise InvalidMedicationChangeError(f"{where}.action must be new, change or discontinue.")
    for field, limit in _TEXT_FIELDS.items():
        value = item[field]
        if value is None:
            continue
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise InvalidMedicationChangeError(f"{where}.{field} must be non-empty text.")
        item[field] = value.strip()
    if item["name"] is None:
        raise InvalidMedicationChangeError(f"{where}.name is required.")
    for field in _DATE_FIELDS:
        if item[field] is not None:
            try:
                item[field] = date.fromisoformat(item[field]).isoformat()
            except (TypeError, ValueError):
                raise InvalidMedicationChangeError(f"{where}.{field} must be YYYY-MM-DD.") from None
    if item["action"] == "new":
        if item["medication_id"] is not None:
            raise InvalidMedicationChangeError(f"{where}: a new medication has no medication_id.")
    else:
        try:
            item["medication_id"] = str(UUID(item["medication_id"]))
        except (TypeError, ValueError, AttributeError):
            raise InvalidMedicationChangeError(
                f"{where}.medication_id must identify the existing medication."
            ) from None
    if item["action"] in ("new", "change"):
        # Never persist a prescription without an amount and a frequency.
        if (item["dose"] is None and item["strength"] is None) or item["frequency"] is None:
            raise InvalidMedicationChangeError(
                f"{where} needs a dose or strength and a frequency."
            )
    return item


def serialize_medication_changes(
    *, patient_id: UUID, consultation_id: UUID, changes: Sequence[Any]
) -> tuple[list[dict[str, Any]], str]:
    """Validate the batch and return its normalised items plus their SHA-256 digest."""
    if not isinstance(changes, Sequence) or isinstance(changes, (str, bytes)):
        raise InvalidMedicationChangeError("changes must be a list.")
    if not 1 <= len(changes) <= MAX_CHANGES:
        raise InvalidMedicationChangeError(f"changes must contain 1 to {MAX_CHANGES} items.")
    items = [_normalise(index, change) for index, change in enumerate(changes)]
    targets = [item["medication_id"] for item in items if item["medication_id"]]
    if len(targets) != len(set(targets)):
        raise InvalidMedicationChangeError("Each existing medication may be changed only once.")
    serialized = json.dumps(
        {"patient_id": str(patient_id), "consultation_id": str(consultation_id),
         "changes": items},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    )
    return items, hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _verify_approval(session: Session, approval_id: UUID, consultation_id: UUID,
                     clinician_id: UUID, content_hash: str) -> None:
    approval = session.execute(_APPROVAL_QUERY, {"approval_id": approval_id}).mappings().one_or_none()
    if approval is None:
        raise MedicationApprovalError("Approval not found.")
    if approval["purpose"] != "medication_changes":
        raise MedicationApprovalError("This approval is not for medication changes.")
    if approval["decision"] != "approved":
        raise MedicationApprovalError("The approval decision is not approved.")
    if approval["consumed_at"] is not None:
        raise MedicationApprovalError("Approval has already been consumed.")
    if (approval["consultation_id"] != consultation_id
            or approval["approving_user_id"] != clinician_id):
        raise MedicationApprovalError("Approval does not belong to this consultation's clinician.")
    if approval["approved_content_hash"] != content_hash:
        raise MedicationApprovalError("Approval does not match these medication changes.")


def _apply(session: Session, item: dict[str, Any], *, patient_id: UUID,
           consultation_id: UUID, clinician_id: UUID, approval_id: UUID) -> tuple[str | None, str | None]:
    """Apply one change. Returns (created medication id, ended medication id)."""
    ended = None
    if item["action"] in ("change", "discontinue"):
        existing = session.execute(
            _MEDICATION_QUERY, {"medication_id": item["medication_id"], "patient_id": patient_id}
        ).mappings().one_or_none()
        if (existing is None or existing["status"] not in ("current", "unknown")
                or existing["name"].strip().lower() != item["name"].lower()):
            raise MedicationNotActiveError("medication_not_active")
        session.execute(_END_MEDICATION_QUERY, {
            "medication_id": item["medication_id"], "consultation_id": consultation_id,
            "ended_on": item["end_date"] if item["action"] == "discontinue" else None,
        })
        ended = item["medication_id"]
    if item["action"] == "discontinue":
        return None, ended
    created = uuid4()
    session.execute(_INSERT_MEDICATION_QUERY, {
        "id": created, "patient_id": patient_id, "name": item["name"],
        "strength": item["strength"], "dose": item["dose"], "route": item["route"],
        "frequency": item["frequency"], "duration": item["duration"],
        "started_on": item["start_date"], "ended_on": item["end_date"],
        "consultation_id": consultation_id, "prescribed_by_user_id": clinician_id,
        "approval_id": approval_id, "replaces_medication_id": item["medication_id"],
    })
    return str(created), ended


def save_medication_changes(
    *, patient_id: UUID, consultation_id: UUID, approval_id: UUID, changes: Sequence[Any]
) -> dict[str, Any]:
    """Apply a batch only with the clinician's unused approval of exactly this batch."""
    items, content_hash = serialize_medication_changes(
        patient_id=patient_id, consultation_id=consultation_id, changes=changes)
    correlation_id = uuid4()
    created_ids: list[str] = []
    ended_ids: list[str] = []
    try:
        with get_session_factory().begin() as session:
            if session.execute(_PATIENT_QUERY, {"patient_id": patient_id}).one_or_none() is None:
                raise MedicationPatientNotFoundError("Patient not found.")
            consultation = session.execute(
                _CONSULTATION_QUERY, {"consultation_id": consultation_id, "patient_id": patient_id}
            ).mappings().one_or_none()
            if consultation is None:
                raise MedicationConsultationNotFoundError(
                    "Consultation not found for the supplied patient.")
            clinician_id = consultation["clinician_id"]
            _verify_approval(session, approval_id, consultation_id, clinician_id, content_hash)
            append_audit_event(
                session, action="medication.approval_verified", record_type="approval",
                record_id=approval_id, outcome="success", correlation_id=correlation_id,
                patient_id=patient_id, consultation_id=consultation_id,
                details={"workflow_stage": "approval_verification", "status": "approved"},
            )
            for item in items:
                created, ended = _apply(session, item, patient_id=patient_id,
                                        consultation_id=consultation_id,
                                        clinician_id=clinician_id, approval_id=approval_id)
                if created:
                    created_ids.append(created)
                if ended:
                    ended_ids.append(ended)
            if session.execute(_CONSUME_APPROVAL_QUERY, {"approval_id": approval_id}).rowcount != 1:
                raise MedicationApprovalError("Approval has already been consumed.")
            counts = {action: sum(1 for i in items if i["action"] == action) for action in ACTIONS}
            append_audit_event(
                session, action="medication.changes_persisted", record_type="approval",
                record_id=approval_id, outcome="success", correlation_id=correlation_id,
                patient_id=patient_id, consultation_id=consultation_id,
                details={
                    "workflow_stage": "medication_persistence", "status": "saved",
                    **{f"{action}_count": count for action, count in counts.items() if count},
                },
            )
    except MedicationApprovalError:
        record_failure_after_rollback(
            action="medication.approval_rejected", record_type="approval",
            record_id=approval_id, correlation_id=correlation_id,
            detail_code="approval_rejected", patient_id=patient_id,
            consultation_id=consultation_id,
        )
        raise
    except MedicationNotActiveError:
        record_failure_after_rollback(
            action="medication.change_refused", record_type="consultation",
            record_id=consultation_id, correlation_id=correlation_id,
            detail_code="medication_not_active", workflow_stage="medication_persistence",
            patient_id=patient_id, consultation_id=consultation_id,
        )
        raise
    except (MedicationPatientNotFoundError, MedicationConsultationNotFoundError):
        raise
    except (DatabaseConfigurationError, DatabaseConnectionError):
        raise
    except SQLAlchemyError:
        logger.error("Medication change database transaction failed.")
        record_failure_after_rollback(
            action="medication.save_failed", record_type="consultation",
            record_id=consultation_id, correlation_id=correlation_id,
            detail_code="database_error", workflow_stage="medication_persistence",
            patient_id=patient_id, consultation_id=consultation_id,
        )
        raise MedicationSaveError(
            "Medication changes could not be saved because the database is unavailable."
        ) from None

    return {
        "status": "saved",
        "approval_consumed": True,
        "created_medication_ids": created_ids,
        "ended_medication_ids": ended_ids,
    }
