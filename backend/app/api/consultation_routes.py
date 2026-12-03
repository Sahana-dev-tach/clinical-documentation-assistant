"""Read-only list of the current clinician's consultations, for the doctor dashboard.

Uses the DEVELOPMENT-ONLY clinician identity; this is not production authentication.
Only basic patient fields needed to pick a consultation are returned. Clinical record
details (allergies, medications, conditions) are not returned here: the workflows read
them through MCP.
"""

import json
import logging
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.dev_identity import ClinicianIdentity, get_current_clinician
from app.database.connection import (
    DatabaseConfigurationError,
    DatabaseConnectionError,
    get_session_factory,
)
from app.models import ClinicalNote, Consultation, FollowUpRequest, Patient
from app.models.enums import FollowUpStatus
from app.schemas.clinical_note import has_follow_up_plan

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/consultations", tags=["doctor dashboard"])

# The one definition of "pending" used by the dashboard count and by the pending
# follow-ups list (follow_up_routes.py), so the two can never disagree.
PENDING_FOLLOW_UP_STATUS = FollowUpStatus.PENDING_SCHEDULING.value
# A rejected or cancelled request does not count as the follow-up being arranged.
INACTIVE_FOLLOW_UP_STATUSES = {FollowUpStatus.REJECTED.value, FollowUpStatus.CANCELLED.value}

DATABASE_ERRORS = (DatabaseConfigurationError, DatabaseConnectionError, SQLAlchemyError)


def patient_fields(patient: Patient) -> dict[str, Any]:
    """The basic patient fields the dashboard shows (no clinical record details)."""
    return {
        "id": str(patient.id),
        "reference_code": patient.reference_code,
        "given_name": patient.given_name,
        "family_name": patient.family_name,
        "date_of_birth": patient.date_of_birth.isoformat() if patient.date_of_birth else None,
    }


def _documentation_status(session: Session, consultation_ids: list[UUID]) -> dict[UUID, dict]:
    """Saved note versions, the latest follow-up request status, and the time of the
    latest documentation activity (note signed or follow-up created) per consultation."""
    status: dict[UUID, dict] = {
        cid: {"saved_note_count": 0, "latest_follow_up_status": None,
              "pending_follow_up_count": 0, "_activity": None,
              "_has_plan": False, "_has_active_follow_up": False}
        for cid in consultation_ids
    }
    if not consultation_ids:
        return status
    note_counts = session.execute(
        select(ClinicalNote.consultation_id, func.count(), func.max(ClinicalNote.created_at))
        .where(ClinicalNote.consultation_id.in_(consultation_ids))
        .group_by(ClinicalNote.consultation_id)
    ).all()
    for consultation_id, count, latest_note_at in note_counts:
        status[consultation_id]["saved_note_count"] = count
        status[consultation_id]["_activity"] = latest_note_at
    # Only a yes/no about the signed note's follow-up plan leaves this function; the note
    # text itself is never returned by the dashboard list.
    notes = session.execute(
        select(ClinicalNote.consultation_id, ClinicalNote.content)
        .where(ClinicalNote.consultation_id.in_(consultation_ids))
        .order_by(ClinicalNote.version)
    ).all()
    for consultation_id, content in notes:  # lowest version first, so the latest wins
        status[consultation_id]["_has_plan"] = _note_has_follow_up_plan(content)
    follow_ups = session.execute(
        select(FollowUpRequest.consultation_id, FollowUpRequest.status,
               FollowUpRequest.created_at)
        .where(FollowUpRequest.consultation_id.in_(consultation_ids))
        .order_by(FollowUpRequest.created_at)
    ).all()
    for consultation_id, follow_up_status, created_at in follow_ups:  # oldest first
        status[consultation_id]["latest_follow_up_status"] = follow_up_status
        previous = status[consultation_id]["_activity"]
        status[consultation_id]["_activity"] = max(filter(None, (previous, created_at)))
        if follow_up_status not in INACTIVE_FOLLOW_UP_STATUSES:
            status[consultation_id]["_has_active_follow_up"] = True
        if follow_up_status == PENDING_FOLLOW_UP_STATUS:
            # Every pending request counts, not only the latest one per consultation.
            status[consultation_id]["pending_follow_up_count"] += 1
    return status


def _note_has_follow_up_plan(content: str) -> bool:
    try:
        return has_follow_up_plan(json.loads(content))
    except (ValueError, TypeError, AttributeError):
        return True  # unreadable note: flag it so the clinician checks it


def query_consultations(session: Session, clinician_id: UUID) -> list[dict[str, Any]]:
    """The clinician's own consultations, newest first, with basic patient fields and
    the documentation saved so far."""
    rows = session.execute(
        select(Consultation, Patient)
        .join(Patient, Patient.id == Consultation.patient_id)
        .where(Consultation.clinician_id == clinician_id)
        .order_by(Consultation.started_at.desc())
    ).all()
    documentation = _documentation_status(session, [c.id for c, _ in rows])
    result = []
    for consultation, patient in rows:
        doc = dict(documentation[consultation.id])
        activity = doc.pop("_activity")
        has_plan = doc.pop("_has_plan")
        has_active_follow_up = doc.pop("_has_active_follow_up")
        # The latest real activity: the visit itself, a signed note, or a follow-up.
        last_activity = max(filter(None, (consultation.started_at, activity)))
        result.append({
            "consultation_id": str(consultation.id),
            "status": consultation.status,
            "started_at": consultation.started_at.isoformat(),
            "last_activity_at": last_activity.isoformat(),
            **doc,
            # The signed note has a follow-up plan, but the clinician has neither created
            # a request nor recorded that none is needed.
            "follow_up_missing": (
                has_plan and not has_active_follow_up
                and consultation.follow_up_not_needed_reason is None
            ),
            "follow_up_not_needed_reason": consultation.follow_up_not_needed_reason,
            "patient": patient_fields(patient),
        })
    return result


def load_consultations(clinician_id: UUID) -> list[dict[str, Any]]:
    with get_session_factory()() as session:
        return query_consultations(session, clinician_id)


@router.get("")
def list_consultations(
    clinician: ClinicianIdentity = Depends(get_current_clinician),
) -> list[dict[str, Any]]:
    try:
        return load_consultations(clinician.user_id)
    except DATABASE_ERRORS:
        logger.error("Consultation list could not be loaded from the database.")
        raise HTTPException(
            status_code=503, detail="Consultations are unavailable: the database is not reachable."
        ) from None
