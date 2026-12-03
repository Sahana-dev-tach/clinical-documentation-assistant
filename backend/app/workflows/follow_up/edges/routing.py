"""Routing after the doctor's decision in the follow-up workflow.

Each function returns the name of the next node. The ``Literal`` return type lists every
possible next node, which LangGraph reads to draw and check the graph.
"""

from typing import Literal

from app.workflows.follow_up.state import FollowUpState


def after_doctor_review(
    state: FollowUpState,
) -> Literal["approval_gate", "validate_follow_up", "record_rejected", "doctor_review"]:
    if state.get("refusal_code"):
        return "doctor_review"  # the reply could not be used: ask the doctor again
    action = state["review"]["action"]
    if action == "reject":
        return "record_rejected"
    if action == "edit":
        return "validate_follow_up"  # an edited request is always validated again
    return "approval_gate"


def after_approval_gate(state: FollowUpState) -> Literal["approve_follow_up", "doctor_review"]:
    if state.get("refusal_code"):
        return "doctor_review"  # the gate refused approval: back to the doctor
    return "approve_follow_up"
