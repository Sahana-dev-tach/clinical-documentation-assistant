"""Step 6: the separate follow-up workflow."""

import asyncio
from typing import Any

from app.core.dev_identity import ClinicianIdentity
from app.mcp_client.client import MCPConnectionError, MCPRequestTimeoutError, MCPToolExecutionError
from app.workflows import runner
from app.workflows.common.state import ReviewDecision
from app.workflows.follow_up.state import StartFollowUpWorkflowRequest
from tests.synthetic_clinical import CLINICIAN_ID, CONSULTATION_ID, PATIENT_ID, SEGMENTS
from tests.workflow_fakes import FakeService, context

CLINICIAN = ClinicianIdentity(user_id=CLINICIAN_ID)


def _follow_up(**overrides: Any) -> dict[str, Any]:
    return {
        "follow_up_type": "Cough review",
        "requested_interval_value": 2,
        "requested_interval_unit": "weeks",
        "clinical_reason": "Review cough",
        "patient_response": "accepted",
        "provenance": "ai_generated",
        "evidence": [{"source_id": "s4", "quote": "review in 2 weeks if the cough persists"}],
        **overrides,
    }


def _run(
    service: FakeService, follow_up: dict, *decisions: ReviewDecision, consumed=None
) -> list[dict]:
    async def scenario():
        request = StartFollowUpWorkflowRequest(
            patient_id=PATIENT_ID, source_segments=[s.model_dump() for s in SEGMENTS],
            follow_up=follow_up,
        )
        views = [await runner.start_follow_up_workflow(context(service), CLINICIAN,
                                                       CONSULTATION_ID, request)]
        for decision in decisions:
            views.append(await runner.resume_workflow(context(service, consumed), CLINICIAN,
                                                      views[0]["thread_id"], decision))
        return views

    return asyncio.run(scenario())


APPROVE = ReviewDecision(action="approve", review_confirmed=True)


def test_follow_up_uses_only_follow_up_tools_and_is_never_an_appointment() -> None:
    service = FakeService()
    paused, done = _run(service, _follow_up(), APPROVE)

    assert paused["status"] == "awaiting_review"
    assert paused["appointment_confirmed"] is False
    assert done["status"] == "saved"
    assert done["follow_up_request_id"] == "request-1"
    assert done["follow_up_request_status"] == "pending_scheduling"
    assert done["appointment_confirmed"] is False
    assert service.writes() == ["approve_follow_up", "create_follow_up"]
    assert service.audit_actions() == ["workflow.started"]
    assert all(args[-1] == "follow_up" for name, args in service.calls
               if name == "record_workflow_event")


def test_booked_wording_blocks_the_follow_up() -> None:
    service = FakeService()
    (view,) = _run(service, _follow_up(clinical_reason="Appointment booked to review cough"))

    assert view["status"] == "blocked"
    assert service.writes() == []
    assert service.audit_actions() == ["workflow.started", "workflow.blocked"]


def test_edited_follow_up_is_validated_again() -> None:
    service = FakeService()
    edit = ReviewDecision(action="edit", follow_up=_follow_up(requested_interval_value=6))
    _, edited = _run(service, _follow_up(), edit)

    assert edited["status"] == "blocked"  # 6 weeks is not supported by the evidence
    assert edited["follow_up"]["requested_interval_value"] == 6
    assert service.writes() == []


def test_follow_up_edit_with_a_note_draft_is_rejected() -> None:
    service = FakeService()
    wrong = ReviewDecision(action="edit", draft={"assessment": {}})
    _, view = _run(service, _follow_up(), wrong)

    assert (view["status"], view["refusal_code"]) == ("awaiting_review", "INVALID_EDIT")


def test_reject_creates_nothing_and_is_audited() -> None:
    service = FakeService()
    _, view = _run(service, _follow_up(), ReviewDecision(action="reject"))

    assert view["status"] == "rejected"
    assert service.writes() == []
    assert service.audit_actions() == ["workflow.started", "workflow.rejected"]


def test_approve_without_review_confirmation_is_refused() -> None:
    service = FakeService()
    _, view = _run(service, _follow_up(), ReviewDecision(action="approve"))

    assert view["status"] == "awaiting_review"
    assert view["refusal_code"] is not None
    assert service.writes() == []


def test_follow_up_approval_failure_never_creates_a_request() -> None:
    service = FakeService()
    service.failures["approve_follow_up"] = [MCPToolExecutionError("x")]
    _, view = _run(service, _follow_up(), APPROVE)

    assert (view["status"], view["error_code"]) == ("failed", "approval_failed")
    assert service.writes() == ["approve_follow_up"]


def test_create_timeout_is_reconciled_when_the_approval_was_consumed() -> None:
    service = FakeService()
    service.failures["create_follow_up"] = [MCPRequestTimeoutError("x")]
    _, view = _run(service, _follow_up(), APPROVE,
                   consumed={"follow_up_request_id": "request-9"})

    assert (view["status"], view["follow_up_request_id"]) == ("saved", "request-9")
    assert view["appointment_confirmed"] is False
    assert service.writes().count("create_follow_up") == 1


def test_create_timeout_without_consumption_is_unconfirmed_and_not_retried() -> None:
    service = FakeService()
    service.failures["create_follow_up"] = [MCPConnectionError("x")]
    _, view = _run(service, _follow_up(), APPROVE)

    assert (view["status"], view["error_code"]) == ("save_unconfirmed", "save_outcome_unknown")
    assert service.writes() == ["approve_follow_up", "create_follow_up"]
