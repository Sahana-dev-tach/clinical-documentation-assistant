from typing import Any

from langgraph.runtime import Runtime

from app.mcp_client.client import MCPClientError
from app.schemas.clinical_note import FollowUpDraft
from app.workflows.common.nodes.helpers import failed, find_saved_record, get_ids
from app.workflows.common.state import WorkflowContext
from app.workflows.follow_up.state import FollowUpState


async def save_follow_up(state: FollowUpState, runtime: Runtime[WorkflowContext]) -> dict[str, Any]:
    """Create the follow-up request through MCP. The MCP server re-checks the approval.

    The request is created as ``pending_scheduling``; it is never a confirmed appointment.
    """
    if state.get("follow_up_request_id"):
        return {"status": "saved"}  # never create twice
    patient_id, consultation_id = get_ids(state)
    try:
        created = await runtime.context.service.create_follow_up(
            patient_id, consultation_id, FollowUpDraft.model_validate(state["follow_up"]),
            state["approval_id"],
        )
        return {
            "follow_up_request_id": created["request_id"],
            "follow_up_request_status": created.get("status"),
            "status": "saved",
        }
    except MCPClientError as exc:
        found = await find_saved_record(
            runtime.context, state["approval_id"], exc, "follow_up_request_id"
        )

    if found is None:
        return {"status": "save_unconfirmed", "error_code": "save_outcome_unknown"}
    if not found:
        return failed("save_rejected")
    return {"follow_up_request_id": found["follow_up_request_id"], "status": "saved"}
