from typing import Any
from uuid import UUID

from app.guardrails.context import build_clinical_facts
from app.services.note_generator import NoteGenerationError, generate_note_draft
from app.workflows.common.nodes.helpers import failed, get_segments, guardrail_error
from app.workflows.note.state import NoteState


async def generate_note(state: NoteState) -> dict[str, Any]:
    """Ask the OpenAI model for a draft note.

    The draft goes straight to validate_note (the guardrails) and then to the doctor.
    If generation fails, the workflow stops with status "failed" and a generation error
    code, so no draft reaches the doctor.
    """
    facts, _ = build_clinical_facts(state["record"], expected_patient_id=UUID(state["patient_id"]))
    if facts is None:
        return guardrail_error("generate")
    try:
        draft = await generate_note_draft(get_segments(state), facts)
    except NoteGenerationError as exc:
        return failed(exc.code)
    # The model returns the note and medication changes together; they are stored and
    # reviewed separately, so the note text (and its approval hash) is unaffected.
    changes = getattr(draft, "medication_changes", ())
    return {
        "draft": draft.model_dump(mode="json", exclude={"medication_changes"}),
        "medication_changes": [c.model_dump(mode="json") for c in changes],
    }
