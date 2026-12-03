from typing import Any

from app.guardrails.approval_gate import ApprovalRefused, check_approval
from app.guardrails.result import GuardrailReport
from app.workflows.common.nodes.review import approval_gate as common_approval_gate
from app.workflows.note.state import NoteState


async def approval_gate(state: NoteState) -> dict[str, Any]:
    """The shared approval gate for the note, then the same gate for medication changes.

    Medication changes need their own confirmation and exact acknowledgements, and a
    BLOCK in their report refuses the whole approval, so nothing is saved.

    This node is typed with NoteState on purpose: LangGraph passes a node only the state
    keys its type declares, and the shared gate's state type has no medication fields.
    """
    result = await common_approval_gate(state)
    if result["refusal_code"] or not state.get("medication_changes"):
        return result
    review = state["review"]
    try:
        check_approval(
            GuardrailReport.model_validate(state["medication_report"]),
            review_confirmed=review.get("medications_confirmed", False),
            acknowledged_finding_ids=review.get("acknowledged_medication_finding_ids", ()),
        )
    except ApprovalRefused as exc:
        return {"refusal_code": f"MEDICATION_{exc.code.value}"}
    return result
