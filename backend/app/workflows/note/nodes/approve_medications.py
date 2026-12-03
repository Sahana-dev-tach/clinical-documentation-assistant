from typing import Any

from langgraph.runtime import Runtime

from app.mcp_client.client import MCPClientError
from app.services.clinical_documentation import medication_changes_payload
from app.workflows.common.nodes.helpers import get_clinician, get_ids
from app.workflows.common.state import WorkflowContext
from app.workflows.note.state import NoteState


async def approve_medications(state: NoteState, runtime: Runtime[WorkflowContext]) -> dict[str, Any]:
    """Record the doctor's approval of the exact medication changes (a separate,
    single-use approval with purpose ``medication_changes``). Runs only after the note
    is saved and the approval gate accepted the medication review."""
    if state.get("medication_approval_id"):
        return {}  # already approved
    patient_id, consultation_id = get_ids(state)
    payload = medication_changes_payload(state["medication_changes"], state["record"])
    try:
        approval = await runtime.context.service.approve_medication_changes(
            get_clinician(state), patient_id, consultation_id, payload
        )
    except MCPClientError:
        return {"medication_status": "failed", "medication_error_code": "approval_failed"}
    return {"medication_approval_id": approval["approval_id"]}
