"""Read-only queries for one patient's existing clinical record."""

import logging
from datetime import date
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Uuid, bindparam, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from database.connection import (
    DatabaseConnectionError,
    get_session_factory,
)
from services.audit_events import (
    CLAIMED_USER_AUTH_MODE,
    append_audit_event,
    record_failure_after_rollback,
)

logger = logging.getLogger(__name__)

_PATIENT_ID = bindparam("patient_id", type_=Uuid(as_uuid=True))
_PATIENT_QUERY = text(
    """
    SELECT id, reference_code, given_name, family_name, date_of_birth
    FROM patients
    WHERE id = :patient_id
    """
).bindparams(_PATIENT_ID)
_CONDITIONS_QUERY = text(
    """
    SELECT name, status
    FROM medical_conditions
    WHERE patient_id = :patient_id
    ORDER BY name, id
    """
).bindparams(_PATIENT_ID)
_MEDICATION_COLUMNS = """
    id, name, strength, dose, route, frequency, duration, status, started_on, ended_on,
    consultation_id, replaces_medication_id, ended_in_consultation_id
"""
_CURRENT_MEDICATIONS_QUERY = text(
    f"""
    SELECT {_MEDICATION_COLUMNS}
    FROM medications
    WHERE patient_id = :patient_id AND status IN ('current', 'unknown')
    ORDER BY name, id
    """
).bindparams(_PATIENT_ID)
# Changed and discontinued medications stay in the record as history.
_MEDICATION_HISTORY_QUERY = text(
    f"""
    SELECT {_MEDICATION_COLUMNS}
    FROM medications
    WHERE patient_id = :patient_id AND status = 'historical'
    ORDER BY updated_at DESC, name, id
    """
).bindparams(_PATIENT_ID)
_ALLERGIES_QUERY = text(
    """
    SELECT status, substance, reaction, severity
    FROM allergies
    WHERE patient_id = :patient_id
    ORDER BY status, substance, id
    """
).bindparams(_PATIENT_ID)


_CONSULTATION_ACCESS_QUERY = text(
    """
    SELECT clinician_id
    FROM consultations
    WHERE id = :consultation_id AND patient_id = :patient_id
    """
).bindparams(
    _PATIENT_ID,
    bindparam("consultation_id", type_=Uuid(as_uuid=True)),
)


class PatientNotFoundError(LookupError):
    """Raised when the requested patient UUID has no matching record."""


class PatientRecordAccessDeniedError(PermissionError):
    """Raised when the requester is not the clinician for this patient's consultation."""


def _iso_date(value: date | None) -> str | None:
    return value.isoformat() if value is not None else None


def _optional_id(value: Any) -> str | None:
    return str(value) if value is not None else None


def _medication_item(row: Any) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "name": row["name"],
        "strength": row["strength"],
        "dose": row["dose"],
        "route": row["route"],
        "frequency": row["frequency"],
        "duration": row["duration"],
        "status": row["status"],
        "started_on": _iso_date(row["started_on"]),
        "ended_on": _iso_date(row["ended_on"]),
        "source_consultation_id": _optional_id(row["consultation_id"]),
        "replaces_medication_id": _optional_id(row["replaces_medication_id"]),
        "ended_in_consultation_id": _optional_id(row["ended_in_consultation_id"]),
    }


def _fetch_patient_record(session: Session, patient_id: UUID) -> dict[str, Any]:
    patient = session.execute(
        _PATIENT_QUERY,
        {"patient_id": patient_id},
    ).mappings().one_or_none()
    if patient is None:
        raise PatientNotFoundError("Patient not found.")

    conditions = session.execute(
        _CONDITIONS_QUERY,
        {"patient_id": patient_id},
    ).mappings().all()
    medications = session.execute(
        _CURRENT_MEDICATIONS_QUERY,
        {"patient_id": patient_id},
    ).mappings().all()
    allergies = session.execute(
        _ALLERGIES_QUERY,
        {"patient_id": patient_id},
    ).mappings().all()

    condition_items = [
        {"name": row["name"], "status": row["status"]}
        for row in conditions
    ]
    history = session.execute(
        _MEDICATION_HISTORY_QUERY,
        {"patient_id": patient_id},
    ).mappings().all()
    medication_items = [_medication_item(row) for row in medications]
    history_items = [_medication_item(row) for row in history]
    allergy_items = [
        {
            "status": row["status"],
            "substance": row["substance"],
            "reaction": row["reaction"],
            "severity": row["severity"],
        }
        for row in allergies
    ]

    return {
        "patient": {
            "id": str(patient["id"]),
            "reference_code": patient["reference_code"],
            "given_name": patient["given_name"],
            "family_name": patient["family_name"],
            "date_of_birth": _iso_date(patient["date_of_birth"]),
        },
        "medical_conditions": {
            "information_status": (
                "available" if condition_items else "no_records"
            ),
            "items": condition_items,
        },
        "current_medications": {
            "information_status": (
                "available" if medication_items else "no_current_records"
            ),
            "items": medication_items,
        },
        "allergies": {
            "information_status": "available" if allergy_items else "no_records",
            "items": allergy_items,
        },
        "medication_history": {
            "information_status": "available" if history_items else "no_records",
            "items": history_items,
        },
    }


def read_patient_record(
    patient_id: UUID,
    *,
    consultation_id: UUID,
    requesting_user_id: UUID,
) -> dict[str, Any]:
    """Read one patient's record for the clinician of a matching consultation.

    Every outcome is audited with identifiers and fixed codes only; no names, dates of
    birth, or clinical text are written to audit metadata.
    """
    correlation_id = uuid4()
    try:
        with get_session_factory().begin() as session:
            # Authorise before reading any clinical rows.
            clinician_id = session.execute(
                _CONSULTATION_ACCESS_QUERY,
                {"patient_id": patient_id, "consultation_id": consultation_id},
            ).scalar_one_or_none()
            if clinician_id is None or clinician_id != requesting_user_id:
                patient_exists = session.execute(
                    _PATIENT_QUERY, {"patient_id": patient_id}
                ).one_or_none()
                if patient_exists is None:
                    raise PatientNotFoundError("Patient not found.")
                raise PatientRecordAccessDeniedError("Patient record access denied.")
            record = _fetch_patient_record(session, patient_id)
            append_audit_event(
                session,
                action="patient_record.read",
                record_type="patient",
                record_id=patient_id,
                outcome="success",
                correlation_id=correlation_id,
                patient_id=patient_id,
                consultation_id=consultation_id,
                details={
                    "workflow_stage": "patient_record_read",
                    "auth_mode": CLAIMED_USER_AUTH_MODE,
                },
            )
            return record
    except PatientNotFoundError:
        _audit_denied(patient_id, correlation_id, "patient_not_found")
        raise
    except PatientRecordAccessDeniedError:
        # Columns are left empty: the consultation may belong to another patient.
        _audit_denied(patient_id, correlation_id, "access_denied")
        raise
    except SQLAlchemyError:
        logger.error(
            "MCP PostgreSQL query failed; verify DATABASE_URL and server status."
        )
        raise DatabaseConnectionError(
            "The patient record database is unavailable."
        ) from None


def _audit_denied(patient_id: UUID, correlation_id: UUID, detail_code: str) -> None:
    record_failure_after_rollback(
        action="patient_record.access_denied",
        record_type="patient",
        record_id=patient_id,
        correlation_id=correlation_id,
        detail_code=detail_code,
        workflow_stage="patient_record_read",
        auth_mode=CLAIMED_USER_AUTH_MODE,
    )
