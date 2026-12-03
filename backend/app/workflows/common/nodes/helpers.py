"""Small helpers used by nodes in both workflows."""

import logging
from typing import Any
from uuid import UUID

from app.core.dev_identity import ClinicianIdentity
from app.guardrails.result import Decision, Finding, FindingCode, GuardrailReport, Severity, finding
from app.mcp_client.client import MCPClientError, MCPConnectionError, MCPRequestTimeoutError
from app.schemas.clinical_context import SourceSegment
from app.workflows.common.state import BaseWorkflowState, WorkflowContext

logger = logging.getLogger(__name__)


def get_clinician(state: BaseWorkflowState) -> ClinicianIdentity:
    return ClinicianIdentity(user_id=UUID(state["clinician_user_id"]))


def get_segments(state: BaseWorkflowState) -> list[SourceSegment]:
    return [SourceSegment.model_validate(s) for s in state["source_segments"]]


def get_ids(state: BaseWorkflowState) -> tuple[UUID, UUID]:
    return UUID(state["patient_id"]), UUID(state["consultation_id"])


def failed(error_code: str) -> dict[str, Any]:
    return {"status": "failed", "error_code": error_code}


def report_update(findings: list[Finding]) -> dict[str, Any]:
    """Store a guardrail report; a BLOCK decision stops the workflow."""
    report = GuardrailReport.from_findings(findings)
    update: dict[str, Any] = {"report": report.model_dump(mode="json")}
    if report.decision == Decision.BLOCK:
        update["status"] = "blocked"
    return update


def guardrail_error(stage: str) -> dict[str, Any]:
    """A guardrail check crashed: fail closed by blocking."""
    logger.error("Workflow guardrail stage '%s' failed; blocking.", stage)
    return report_update(
        [finding(FindingCode.GUARDRAIL_CHECK_FAILED, Severity.BLOCK, f"workflow.{stage}")]
    )


async def find_saved_record(
    context: WorkflowContext, approval_id: str, error: MCPClientError, saved_field: str
) -> dict[str, Any] | None:
    """After a failed save, check whether the approval was in fact used.

    Returns the saved row if it was, ``{}`` if the server rejected the save, or ``None``
    if the outcome is unknown (connection or timeout error).
    """
    try:
        consumed = await context.find_consumed_approval(approval_id)
    except Exception:  # noqa: BLE001 - lookup is best effort
        consumed = None
    if consumed and consumed.get(saved_field):
        return consumed
    if isinstance(error, (MCPConnectionError, MCPRequestTimeoutError)):
        return None
    return {}
