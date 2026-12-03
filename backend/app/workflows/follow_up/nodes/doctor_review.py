from typing import Any

from pydantic import ValidationError

from app.schemas.clinical_note import FollowUpDraft
from app.workflows.common.nodes.review import ask_doctor, review_summary
from app.workflows.follow_up.state import FollowUpState


async def doctor_review(state: FollowUpState) -> dict[str, Any]:
    """Wait for the doctor's decision. An edit must be a valid FollowUpDraft."""
    decision = ask_doctor(state)
    if decision is None:
        return {"refusal_code": "INVALID_REVIEW"}
    if decision.action != "edit":
        return {"review": review_summary(decision), "refusal_code": None}

    try:
        edited = FollowUpDraft.model_validate(decision.follow_up)
    except ValidationError:
        return {"refusal_code": "INVALID_EDIT"}
    # The edited request replaces the old one; routing then sends it to validate_follow_up.
    return {
        "review": review_summary(decision),
        "follow_up": edited.model_dump(mode="json"),
        "refusal_code": None,
    }
