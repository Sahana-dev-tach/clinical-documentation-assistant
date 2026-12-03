"""Routing after the doctor's decision in the note workflow.

Each function returns the name of the next node. The ``Literal`` return type lists every
possible next node, which LangGraph reads to draw and check the graph.
"""

from typing import Literal

from langgraph.graph import END

from app.schemas.clinical_note import PERSISTED_MEDICATION_ACTIONS
from app.workflows.note.state import NoteState


def after_doctor_review(
    state: NoteState,
) -> Literal["approval_gate", "validate_note", "record_rejected", "doctor_review"]:
    if state.get("refusal_code"):
        return "doctor_review"  # the reply could not be used: ask the doctor again
    action = state["review"]["action"]
    if action == "reject":
        return "record_rejected"
    if action == "edit":
        return "validate_note"  # an edited draft is always validated again
    return "approval_gate"


def after_approval_gate(state: NoteState) -> Literal["approve_note", "doctor_review"]:
    if state.get("refusal_code"):
        return "doctor_review"  # the gate refused approval: back to the doctor
    return "approve_note"


def _has_medication_writes(state: NoteState) -> bool:
    return any(c["action"] in PERSISTED_MEDICATION_ACTIONS
               for c in state.get("medication_changes", []))


def after_save_note(state: NoteState) -> Literal["approve_medications", "__end__"]:
    """Medication changes are persisted only after the note itself is confirmed saved."""
    if state.get("status") == "saved" and _has_medication_writes(state):
        return "approve_medications"
    return END


def after_approve_medications(state: NoteState) -> Literal["save_medications", "__end__"]:
    if state.get("medication_status") == "failed":
        return END
    return "save_medications"
