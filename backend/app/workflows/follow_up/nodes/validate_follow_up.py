from typing import Any
from uuid import UUID

from app.guardrails.pipeline import run_follow_up_guardrails
from app.guardrails.result import Decision
from app.schemas.clinical_note import FollowUpDraft
from app.workflows.common.nodes.helpers import get_segments, guardrail_error
from app.workflows.follow_up.state import FollowUpState


async def validate_follow_up(state: FollowUpState) -> dict[str, Any]:
    """Run the follow-up guardrails. Supplied and doctor-edited drafts both come through
    here; booked-appointment wording is a hard block."""
    try:
        report = run_follow_up_guardrails(
            draft=FollowUpDraft.model_validate(state["follow_up"]),
            segments=get_segments(state),
            record=state["record"],
            patient_id=UUID(state["patient_id"]),
        )
    except Exception:  # noqa: BLE001 - fail closed
        return guardrail_error("output")
    blocked = report.decision == Decision.BLOCK
    return {
        "report": report.model_dump(mode="json"),
        "status": "blocked" if blocked else "awaiting_review",
    }
