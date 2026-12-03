"""LangGraph workflow endpoints: start, doctor review (resume), and status.

Uses the DEVELOPMENT-ONLY clinician identity; this is not production authentication.
"""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from app.api.mcp_routes import get_mcp_client
from app.core.dev_identity import ClinicianIdentity, get_current_clinician
from app.mcp_client.client import MCPClientService
from app.services.clinical_documentation import ClinicalDocumentationService
from app.workflows import runner
from app.workflows.common.state import ReviewDecision, WorkflowContext
from app.workflows.follow_up.state import StartFollowUpWorkflowRequest
from app.workflows.note.state import StartNoteWorkflowRequest

router = APIRouter(tags=["clinical workflows"])


def get_workflow_context(
    client: MCPClientService = Depends(get_mcp_client),
) -> WorkflowContext:
    return WorkflowContext(
        service=ClinicalDocumentationService(client),
        find_consumed_approval=runner.find_consumed_approval,
        has_signed_note=runner.has_signed_note,
    )


async def _run(operation: Any) -> dict[str, Any]:
    try:
        return await operation
    except runner.WorkflowNotFoundError:
        raise HTTPException(status_code=404, detail="Workflow not found.") from None
    except runner.WorkflowForbiddenError:
        raise HTTPException(status_code=403, detail="This workflow belongs to another clinician.") from None
    except runner.WorkflowNotAwaitingReviewError:
        raise HTTPException(status_code=409, detail="Workflow is not waiting for review.") from None
    except runner.WorkflowBusyError:
        raise HTTPException(status_code=409, detail="Workflow is already being processed.") from None
    except runner.ConsultationNoteLockedError:
        raise HTTPException(status_code=409, detail={
            "code": "note_locked",
            "message": "This consultation already has a signed clinical note. "
                       "Signed notes are locked and cannot be replaced.",
        }) from None
    except runner.NoteLockUnknownError:
        raise HTTPException(
            status_code=503,
            detail="Could not check whether this consultation's note is signed: "
                   "the database is not reachable.",
        ) from None


@router.post("/consultations/{consultation_id}/workflows/note")
async def start_note_workflow(
    consultation_id: UUID,
    body: StartNoteWorkflowRequest,
    clinician: ClinicianIdentity = Depends(get_current_clinician),
    context: WorkflowContext = Depends(get_workflow_context),
) -> dict[str, Any]:
    """Generate (OpenAI) and check a draft, then pause for doctor review. Saves nothing."""
    return await _run(runner.start_note_workflow(context, clinician, consultation_id, body))


@router.post("/consultations/{consultation_id}/workflows/follow-up")
async def start_follow_up_workflow(
    consultation_id: UUID,
    body: StartFollowUpWorkflowRequest,
    clinician: ClinicianIdentity = Depends(get_current_clinician),
    context: WorkflowContext = Depends(get_workflow_context),
) -> dict[str, Any]:
    """Check a clinician-supplied follow-up request, then pause for review."""
    return await _run(runner.start_follow_up_workflow(context, clinician, consultation_id, body))


@router.post("/workflows/{thread_id}/resume")
async def resume_workflow(
    thread_id: str,
    body: ReviewDecision,
    clinician: ClinicianIdentity = Depends(get_current_clinician),
    context: WorkflowContext = Depends(get_workflow_context),
) -> dict[str, Any]:
    """The doctor's decision: approve, edit (validated again), or reject."""
    return await _run(runner.resume_workflow(context, clinician, thread_id, body))


@router.get("/workflows/{thread_id}")
async def get_workflow(
    thread_id: str,
    clinician: ClinicianIdentity = Depends(get_current_clinician),
) -> dict[str, Any]:
    return await _run(runner.get_workflow(clinician, thread_id))
