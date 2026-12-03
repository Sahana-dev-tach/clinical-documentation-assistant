"""Read-only list of the current clinician's follow-up requests, for the doctor dashboard.

Uses the DEVELOPMENT-ONLY clinician identity; this is not production authentication.
Only requests on the clinician's own consultations are returned. Nothing here creates,
schedules, or changes a request: requests are still created only by the follow-up
workflow through MCP, after the clinician's approval.

Like the consultation list, this read goes directly to PostgreSQL (read-only) and is not
audited. Unlike the consultation list, it returns the clinician-written follow-up reason.
"""

import logging
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.consultation_routes import (
    DATABASE_ERRORS,
    PENDING_FOLLOW_UP_STATUS,
    patient_fields,
)
from app.core.dev_identity import ClinicianIdentity, get_current_clinician
from app.database.connection import get_session_factory
from app.models import Consultation, FollowUpRequest, Patient
from app.models.enums import FollowUpStatus

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/follow-up-requests", tags=["doctor dashboard"])


def query_follow_up_requests(
    session: Session, clinician_id: UUID, status: str
) -> list[dict[str, Any]]:
    """Requests with ``status`` on the clinician's own consultations, newest first.

    Each request appears once, with its consultation and patient, so a patient with
    several requests appears once per request.
    """
    rows = session.execute(
        select(FollowUpRequest, Consultation, Patient)
        .join(Consultation, Consultation.id == FollowUpRequest.consultation_id)
        .join(Patient, Patient.id == Consultation.patient_id)
        .where(Consultation.clinician_id == clinician_id, FollowUpRequest.status == status)
        .order_by(FollowUpRequest.created_at.desc(), FollowUpRequest.id)
    ).all()
    return [
        {
            "follow_up_request_id": str(request.id),
            "status": request.status,
            "follow_up_type": request.follow_up_type,
            "clinical_reason": request.description,
            "requested_interval_value": request.requested_interval_value,
            "requested_interval_unit": request.requested_interval_unit,
            "patient_response": request.patient_response,
            "created_at": request.created_at.isoformat(),
            # Same shape as a GET /api/consultations row, so the frontend can open the
            # consultation and read the patient record through the existing endpoints.
            "consultation": {
                "consultation_id": str(consultation.id),
                "status": consultation.status,
                "started_at": consultation.started_at.isoformat(),
                "patient": patient_fields(patient),
            },
        }
        for request, consultation, patient in rows
    ]


def load_follow_up_requests(clinician_id: UUID, status: str) -> list[dict[str, Any]]:
    with get_session_factory()() as session:
        return query_follow_up_requests(session, clinician_id, status)


@router.get("")
def list_follow_up_requests(
    status: FollowUpStatus = Query(FollowUpStatus(PENDING_FOLLOW_UP_STATUS)),
    clinician: ClinicianIdentity = Depends(get_current_clinician),
) -> list[dict[str, Any]]:
    """The clinician's follow-up requests with one status (default: pending scheduling)."""
    try:
        return load_follow_up_requests(clinician.user_id, status.value)
    except DATABASE_ERRORS:
        logger.error("Follow-up requests could not be loaded from the database.")
        raise HTTPException(
            status_code=503,
            detail="Follow-up requests are unavailable: the database is not reachable.",
        ) from None
