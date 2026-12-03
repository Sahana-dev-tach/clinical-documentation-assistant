"""Audit nodes: record that a workflow started, was blocked, or was rejected."""

import logging
from typing import Any

from langgraph.runtime import Runtime

from app.mcp_client.client import MCPClientError
from app.workflows.common.nodes.helpers import failed, get_ids
from app.workflows.common.state import BaseWorkflowState, WorkflowContext

logger = logging.getLogger(__name__)


async def _audit(state: BaseWorkflowState, runtime: Runtime[WorkflowContext], action: str) -> bool:
    _, consultation_id = get_ids(state)
    try:
        await runtime.context.service.record_workflow_event(
            action, consultation_id, state["workflow_type"]
        )
        return True
    except MCPClientError:
        logger.error("Workflow audit event could not be recorded.")
        return False


async def record_start(state: BaseWorkflowState, runtime: Runtime[WorkflowContext]) -> dict[str, Any]:
    if not await _audit(state, runtime, "workflow.started"):
        return failed("audit_unavailable")
    return {"status": "running"}


async def record_blocked(state: BaseWorkflowState, runtime: Runtime[WorkflowContext]) -> dict[str, Any]:
    if not await _audit(state, runtime, "workflow.blocked"):
        return failed("audit_unavailable")
    return {"status": "blocked"}


async def record_rejected(state: BaseWorkflowState, runtime: Runtime[WorkflowContext]) -> dict[str, Any]:
    if not await _audit(state, runtime, "workflow.rejected"):
        return failed("audit_unavailable")
    return {"status": "rejected"}
