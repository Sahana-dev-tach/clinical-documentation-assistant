from typing import Any

from langgraph.runtime import Runtime

from app.mcp_client.client import MCPClientError
from app.workflows.common.nodes.helpers import failed, get_clinician, get_ids
from app.workflows.common.state import WorkflowContext
from app.workflows.note.state import NoteState


async def approve_note(state: NoteState, runtime: Runtime[WorkflowContext]) -> dict[str, Any]:
    """Record the doctor's approval of the exact note content with the note approval tool."""
    if state.get("approval_id"):
        return {}  # already approved
    patient_id, consultation_id = get_ids(state)
    # Another draft may have been signed while this one waited for review. If the check
    # itself fails, the MCP server still refuses approval for a locked consultation.
    try:
        locked = await runtime.context.has_signed_note(consultation_id)
    except Exception:  # noqa: BLE001
        locked = False
    if locked:
        return failed("note_locked")
    try:
        approval = await runtime.context.service.approve_note(
            get_clinician(state), patient_id, consultation_id, state["content"]
        )
    except MCPClientError:
        return failed("approval_failed")
    return {"approval_id": approval["approval_id"]}
