from typing import Any
from uuid import UUID

from app.guardrails.pipeline import run_medication_guardrails, run_note_guardrails
from app.guardrails.result import Decision
from app.schemas.clinical_note import MedicationChange, NoteDraft
from app.workflows.common.nodes.helpers import get_segments, guardrail_error
from app.workflows.note.state import NoteState


async def validate_note(state: NoteState) -> dict[str, Any]:
    """Run the output guardrails on the draft. Generated and doctor-edited drafts both
    come through here, so it is the single authoritative check."""
    try:
        segments, patient_id = get_segments(state), UUID(state["patient_id"])
        outcome = run_note_guardrails(
            draft=NoteDraft.model_validate(state["draft"]),
            segments=segments,
            record=state["record"],
            patient_id=patient_id,
        )
        # Medication changes have their own report. Its BLOCK refuses approval until the
        # doctor fixes or removes the item; it does not end the note workflow.
        medication_report, conflicts = run_medication_guardrails(
            changes=[MedicationChange.model_validate(c)
                     for c in state.get("medication_changes", [])],
            segments=segments,
            record=state["record"],
            patient_id=patient_id,
        )
    except Exception:  # noqa: BLE001 - fail closed
        return guardrail_error("output")
    blocked = outcome.report.decision == Decision.BLOCK
    return {
        "report": outcome.report.model_dump(mode="json"),
        "content": outcome.content,
        "medication_report": medication_report.model_dump(mode="json"),
        "medication_conflicts": conflicts,
        "status": "blocked" if blocked else "awaiting_review",
    }
