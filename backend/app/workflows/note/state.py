"""State and start request for the clinical note workflow."""

from typing import Any

from app.workflows.common.state import BaseWorkflowState, StartWorkflowRequest


class NoteState(BaseWorkflowState, total=False):
    draft: dict[str, Any]       # NoteDraft JSON
    content: dict[str, str]     # rendered note: exactly what the doctor approves
    note_id: str | None
    version: int | None
    # Medication changes, reviewed and approved separately from the note text.
    medication_changes: list[dict[str, Any]]      # MedicationChange JSON
    medication_report: dict[str, Any]             # GuardrailReport JSON (codes only)
    medication_conflicts: list[dict[str, Any]]    # possible allergy conflicts, for display
    medication_approval_id: str | None
    # None (nothing to save), "saved", "failed", or "save_unconfirmed". The note's own
    # status stays in "status": a saved note is never undone by a medication failure.
    medication_status: str | None
    medication_error_code: str | None
    medication_result: dict[str, Any] | None      # created / ended medication IDs


class StartNoteWorkflowRequest(StartWorkflowRequest):
    pass
