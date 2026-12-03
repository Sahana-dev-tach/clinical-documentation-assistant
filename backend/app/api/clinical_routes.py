"""Clinician-reviewed note and follow-up endpoints protected by guardrails.

Uses the DEVELOPMENT-ONLY clinician identity; this is not production authentication.
"""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from app.api.mcp_routes import _raise_mcp_http_error, get_mcp_client
from app.core.dev_identity import ClinicianIdentity, get_current_clinician
from app.guardrails.approval_gate import REFUSAL_MESSAGES, ApprovalRefused
from app.mcp_client.client import MCPClientError, MCPClientService
from app.schemas.clinical_requests import (
    FollowUpApprovalRequest,
    FollowUpNotNeededRequest,
    FollowUpValidationRequest,
    NoteApprovalRequest,
    NoteValidationRequest,
)
from app.services.clinical_documentation import (
    ClinicalDocumentationService,
    RecordUnavailableError,
)

router = APIRouter(prefix="/consultations", tags=["clinical documentation"])


def get_service(client: MCPClientService = Depends(get_mcp_client)) -> ClinicalDocumentationService:
    return ClinicalDocumentationService(client)


async def _run(operation: Any) -> Any:
    try:
        return await operation
    except RecordUnavailableError:
        raise HTTPException(
            status_code=403,
            detail="Patient record is not available for this clinician and consultation.",
        ) from None
    except ApprovalRefused as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "refusal_code": exc.code.value,
                "message": REFUSAL_MESSAGES[exc.code],
                "report": exc.report.model_dump(mode="json"),
            },
        ) from None
    except MCPClientError as exc:
        _raise_mcp_http_error(exc)


@router.get("/{consultation_id}/patient-record")
async def get_patient_record(
    consultation_id: UUID,
    patient_id: UUID,
    clinician: ClinicianIdentity = Depends(get_current_clinician),
    service: ClinicalDocumentationService = Depends(get_service),
) -> dict[str, Any]:
    """The patient record through the MCP ``get_patient_record`` tool (read-only).

    The MCP server checks that this clinician owns the consultation and audits every
    read, allowed or denied, exactly as for the workflows.
    """
    return await _run(service.get_record(clinician, patient_id, consultation_id))


@router.post("/{consultation_id}/clinical-note/validate")
async def validate_clinical_note(
    consultation_id: UUID,
    body: NoteValidationRequest,
    clinician: ClinicianIdentity = Depends(get_current_clinician),
    service: ClinicalDocumentationService = Depends(get_service),
) -> dict[str, Any]:
    """Run guardrails only; nothing is approved or saved."""
    outcome = await _run(service.validate_note(clinician, consultation_id, body))
    return {"report": outcome.report.model_dump(mode="json"), "content": outcome.content}


@router.post("/{consultation_id}/clinical-note/approve")
async def approve_clinical_note(
    consultation_id: UUID,
    body: NoteApprovalRequest,
    clinician: ClinicianIdentity = Depends(get_current_clinician),
    service: ClinicalDocumentationService = Depends(get_service),
) -> dict[str, Any]:
    """Record the clinician's approval of the exact rendered content, then save it."""
    return await _run(service.approve_and_save_note(clinician, consultation_id, body))


@router.post("/{consultation_id}/follow-up-request/validate")
async def validate_follow_up_request(
    consultation_id: UUID,
    body: FollowUpValidationRequest,
    clinician: ClinicianIdentity = Depends(get_current_clinician),
    service: ClinicalDocumentationService = Depends(get_service),
) -> dict[str, Any]:
    report = await _run(service.validate_follow_up(clinician, consultation_id, body))
    return {"report": report.model_dump(mode="json")}


@router.post("/{consultation_id}/follow-up-request/approve")
async def approve_follow_up_request(
    consultation_id: UUID,
    body: FollowUpApprovalRequest,
    clinician: ClinicianIdentity = Depends(get_current_clinician),
    service: ClinicalDocumentationService = Depends(get_service),
) -> dict[str, Any]:
    """Approve and create a pending-scheduling request; this never books an appointment."""
    return await _run(service.approve_and_create_follow_up(clinician, consultation_id, body))


@router.post("/{consultation_id}/follow-up-not-needed")
async def record_follow_up_not_needed(
    consultation_id: UUID,
    body: FollowUpNotNeededRequest,
    clinician: ClinicianIdentity = Depends(get_current_clinician),
    service: ClinicalDocumentationService = Depends(get_service),
) -> dict[str, Any]:
    """The clinician's decision that the signed note's follow-up plan needs no request.

    The MCP server checks the consultation has a signed note, no active follow-up
    request, and no earlier decision, and audits the decision (reason code only).
    """
    return await _run(service.record_follow_up_not_needed(
        clinician, body.patient_id, consultation_id, body.reason
    ))
