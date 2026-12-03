from typing import Any

from langgraph.runtime import Runtime

from app.mcp_client.client import MCPClientError
from app.workflows.common.nodes.helpers import failed, find_saved_record, get_ids
from app.workflows.common.state import WorkflowContext
from app.workflows.note.state import NoteState


async def save_note(state: NoteState, runtime: Runtime[WorkflowContext]) -> dict[str, Any]:
    """Save the approved note through MCP. The MCP server re-checks the approval."""
    if state.get("note_id"):
        return {"status": "saved"}  # never save twice
    patient_id, consultation_id = get_ids(state)
    try:
        saved = await runtime.context.service.save_note(
            patient_id, consultation_id, state["approval_id"], state["content"]
        )
        return {"note_id": saved["note_id"], "version": saved["version"], "status": "saved"}
    except MCPClientError as exc:
        found = await find_saved_record(runtime.context, state["approval_id"], exc, "clinical_note_id")

    if found is None:
        return {"status": "save_unconfirmed", "error_code": "save_outcome_unknown"}
    if not found:
        return failed("save_rejected")
    return {"note_id": found["clinical_note_id"], "version": found.get("version"), "status": "saved"}
