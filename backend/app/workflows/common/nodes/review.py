"""The doctor-review pause and the approval gate, shared by both workflows."""

from typing import Any

from langgraph.types import interrupt
from pydantic import ValidationError

from app.guardrails.approval_gate import ApprovalRefused, check_approval
from app.guardrails.result import GuardrailReport
from app.workflows.common.state import BaseWorkflowState, ReviewDecision


def ask_doctor(state: BaseWorkflowState) -> ReviewDecision | None:
    """Pause the workflow and return the doctor's decision, or None if it is invalid.

    Each workflow's own ``doctor_review`` node calls this, then checks the edited
    content against its own schema.
    """
    # interrupt() saves a checkpoint and stops the graph here. When the doctor resumes
    # with Command(resume=...), LangGraph runs the calling node again from its first
    # line and interrupt() returns the doctor's reply. So nothing with side effects may
    # happen before this call.
    reply = interrupt({
        "decision": state["report"]["decision"],
        "refusal_code": state.get("refusal_code"),
    })
    try:
        return ReviewDecision.model_validate(reply)
    except ValidationError:
        return None


def review_summary(decision: ReviewDecision) -> dict[str, Any]:
    """The decision without any edited content (that is stored in its own field)."""
    return decision.model_dump(mode="json", exclude={"draft", "follow_up", "medication_changes"})


async def approval_gate(state: BaseWorkflowState) -> dict[str, Any]:
    """Run the existing approval gate on the doctor's own confirmation and acknowledgements.

    Any BLOCK finding, missing confirmation, or unacknowledged finding refuses approval.
    """
    review = state["review"]
    try:
        check_approval(
            GuardrailReport.model_validate(state["report"]),
            review_confirmed=review["review_confirmed"],
            acknowledged_finding_ids=review["acknowledged_finding_ids"],
        )
    except ApprovalRefused as exc:
        return {"refusal_code": exc.code.value}
    return {"refusal_code": None}
