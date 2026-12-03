import logging
from typing import Any
from uuid import UUID

from langgraph.runtime import Runtime
from pydantic import ValidationError

from app.mcp_client.client import MCPClientError
from app.schemas.clinical_note import MedicationChange, NoteDraft
from app.workflows.common.nodes.review import ask_doctor, review_summary
from app.workflows.common.state import WorkflowContext
from app.workflows.note.state import NoteState

logger = logging.getLogger(__name__)


async def doctor_review(state: NoteState, runtime: Runtime[WorkflowContext]) -> dict[str, Any]:
    """Wait for the doctor's decision.

    An edit may carry the note draft, the medication changes, or both; each must match
    its schema, and routing then sends everything back to validate_note. Removing an
    extracted medication from the list is how the doctor rejects it.
    """
    decision = ask_doctor(state)  # nothing with side effects may happen before this
    if decision is None:
        return {"refusal_code": "INVALID_REVIEW"}
    if decision.action != "edit":
        return {"review": review_summary(decision), "refusal_code": None}

    if decision.follow_up is not None or (decision.draft is None
                                          and decision.medication_changes is None):
        return {"refusal_code": "INVALID_EDIT"}  # not note content
    update: dict[str, Any] = {"review": review_summary(decision), "refusal_code": None}
    try:
        if decision.draft is not None:
            update["draft"] = NoteDraft.model_validate(decision.draft).model_dump(mode="json")
        if decision.medication_changes is not None:
            update["medication_changes"] = [
                MedicationChange.model_validate(c).model_dump(mode="json")
                for c in decision.medication_changes
            ]
    except ValidationError:
        return {"refusal_code": "INVALID_EDIT"}

    removed = len(state.get("medication_changes", [])) - len(update.get("medication_changes", []))
    if decision.medication_changes is not None and removed > 0:
        try:  # code-only audit; a failure here never blocks the doctor's review
            await runtime.context.service.record_workflow_event(
                "workflow.medication_rejected", UUID(state["consultation_id"]), "note")
        except MCPClientError:
            logger.error("Medication rejection audit event could not be recorded.")
    return update
