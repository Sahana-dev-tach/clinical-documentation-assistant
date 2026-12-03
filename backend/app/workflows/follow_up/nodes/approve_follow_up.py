from typing import Any

from langgraph.runtime import Runtime

from app.mcp_client.client import MCPClientError
from app.schemas.clinical_note import FollowUpDraft
from app.workflows.common.nodes.helpers import failed, get_clinician, get_ids
from app.workflows.common.state import WorkflowContext
from app.workflows.follow_up.state import FollowUpState


async def approve_follow_up(
    state: FollowUpState, runtime: Runtime[WorkflowContext]
) -> dict[str, Any]:
    """Record the doctor's approval with the follow-up approval tool (separate from notes)."""
    if state.get("approval_id"):
        return {}  # already approved
    patient_id, consultation_id = get_ids(state)
    try:
        approval = await runtime.context.service.approve_follow_up(
            get_clinician(state), patient_id, consultation_id,
            FollowUpDraft.model_validate(state["follow_up"]),
        )
    except MCPClientError:
        return failed("approval_failed")
    return {"approval_id": approval["approval_id"]}
