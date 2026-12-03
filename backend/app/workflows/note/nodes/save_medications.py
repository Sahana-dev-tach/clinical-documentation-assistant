from typing import Any

from langgraph.runtime import Runtime

from app.mcp_client.client import MCPClientError
from app.services.clinical_documentation import medication_changes_payload
from app.workflows.common.nodes.helpers import find_saved_record, get_ids
from app.workflows.common.state import WorkflowContext
from app.workflows.note.state import NoteState


async def save_medication_changes(state: NoteState, runtime: Runtime[WorkflowContext]) -> dict[str, Any]:
    """Apply the approved changes through MCP. The MCP server re-checks the approval.

    Never retried: if the call fails, the consumed approval shows whether the changes
    were written (the writes and the consumption share one transaction).
    """
    if state.get("medication_status") == "saved":
        return {}  # never save twice
    patient_id, consultation_id = get_ids(state)
    payload = medication_changes_payload(state["medication_changes"], state["record"])
    try:
        saved = await runtime.context.service.save_medication_changes(
            patient_id, consultation_id, state["medication_approval_id"], payload
        )
    except MCPClientError as exc:
        found = await find_saved_record(runtime.context, state["medication_approval_id"], exc, "consumed")
        if found is None:
            return {"medication_status": "save_unconfirmed",
                    "medication_error_code": "save_outcome_unknown"}
        if not found:
            return {"medication_status": "failed", "medication_error_code": "save_rejected"}
        return {"medication_status": "saved", "medication_error_code": None,
                "medication_result": None}  # saved, but the IDs could not be read back
    return {
        "medication_status": "saved",
        "medication_error_code": None,
        "medication_result": {
            "created_medication_ids": saved.get("created_medication_ids", []),
            "ended_medication_ids": saved.get("ended_medication_ids", []),
        },
    }
