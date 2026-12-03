from typing import Any
from uuid import UUID

from app.guardrails.context import build_clinical_facts
from app.workflows.common.nodes.helpers import guardrail_error, report_update
from app.workflows.note.state import NoteState


async def validate_context(state: NoteState) -> dict[str, Any]:
    """Check the patient record is for the right patient and is usable."""
    try:
        _, findings = build_clinical_facts(
            state["record"], expected_patient_id=UUID(state["patient_id"])
        )
        return report_update(findings)
    except Exception:  # noqa: BLE001 - fail closed
        return guardrail_error("context")
