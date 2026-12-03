"""Steps 3-5: the note workflow, its pause/resume paths, and failure handling."""

import asyncio
from typing import Any
from uuid import uuid4

import pytest

from app.core.dev_identity import ClinicianIdentity
from app.mcp_client.client import MCPConnectionError, MCPRequestTimeoutError, MCPToolExecutionError
from app.services.clinical_documentation import RecordUnavailableError
from app.services.note_generator import NoteGenerationError
from app.workflows import runner
from app.workflows.common.nodes import get_patient
from app.workflows.common.state import ReviewDecision
from app.workflows.note.nodes import generate_note as generate_note_node
from app.workflows.note.state import StartNoteWorkflowRequest
from tests.synthetic_clinical import CLINICIAN_ID, CONSULTATION_ID, PATIENT_ID, SEGMENTS, record
from tests.workflow_fakes import FakeService, context

CLINICIAN = ClinicianIdentity(user_id=CLINICIAN_ID)
DENIES_ALLERGIES = {"id": "s5", "text": "Patient denies any allergies."}


@pytest.fixture(autouse=True)
def no_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_patient, "RETRY_DELAY_SECONDS", 0)


def _request(extra_segments: list[dict] | None = None) -> StartNoteWorkflowRequest:
    segments = [s.model_dump() for s in SEGMENTS] + (extra_segments or [])
    return StartNoteWorkflowRequest(patient_id=PATIENT_ID, source_segments=segments)


def _decision(**fields: Any) -> ReviewDecision:
    return ReviewDecision.model_validate({"action": "approve", "review_confirmed": True, **fields})


def _review_ids(view: dict) -> list[str]:
    return [f["id"] for f in view["report"]["findings"] if f["severity"] == "needs_review"]


async def _start(service: FakeService, **kwargs: Any) -> dict:
    ctx = context(service, kwargs.pop("consumed", None))
    return await runner.start_note_workflow(ctx, CLINICIAN, CONSULTATION_ID, _request(**kwargs))


async def _resume(service: FakeService, view: dict, decision: ReviewDecision, consumed=None) -> dict:
    return await runner.resume_workflow(context(service, consumed), CLINICIAN, view["thread_id"], decision)


# ---- start until the pause ----------------------------------------------------------

def test_start_pauses_for_review_without_writing() -> None:
    service = FakeService()
    view = asyncio.run(_start(service))

    assert view["status"] == "awaiting_review"
    assert view["report"]["decision"] == "pass"
    assert view["content"]["history_of_presenting_complaint"].startswith("Patient reports")
    assert service.names() == ["record_workflow_event", "get_record"]
    assert service.audit_actions() == ["workflow.started"]
    assert service.writes() == []
    assert "record" not in view and "source_segments" not in view


def test_blocked_input_stops_before_reading_the_record() -> None:
    service = FakeService()
    view = asyncio.run(_start(service, extra_segments=[{"id": "s1", "text": "duplicate id"}]))

    assert view["status"] == "blocked"
    assert "get_record" not in service.names()
    assert service.audit_actions() == ["workflow.started", "workflow.blocked"]


def test_patient_mismatch_blocks_before_generation() -> None:
    service = FakeService(record(patient_id=uuid4()))
    view = asyncio.run(_start(service))

    assert view["status"] == "blocked"
    assert "draft" not in view
    assert view["report"]["findings"][0]["code"] == "PATIENT_RECORD_MISMATCH"


def test_record_access_denied_fails_without_writes() -> None:
    service = FakeService()
    service.failures["get_record"] = [RecordUnavailableError()]
    view = asyncio.run(_start(service))

    assert (view["status"], view["error_code"]) == ("failed", "record_unavailable")
    assert service.writes() == []


def test_record_read_is_retried_on_connection_errors_only() -> None:
    service = FakeService()
    service.failures["get_record"] = [MCPConnectionError("x"), MCPRequestTimeoutError("x"), None]
    view = asyncio.run(_start(service))

    assert view["status"] == "awaiting_review"
    assert service.names().count("get_record") == 3


@pytest.mark.parametrize("code", ["generation_not_configured", "generation_timeout",
                                  "generation_rate_limited", "generation_invalid_response"])
def test_generation_failure_stops_before_doctor_review(
    monkeypatch: pytest.MonkeyPatch, code: str
) -> None:
    async def fail(segments, facts, settings=None):
        raise NoteGenerationError(code)

    monkeypatch.setattr(generate_note_node, "generate_note_draft", fail)
    service = FakeService()
    view = asyncio.run(_start(service))

    assert (view["status"], view["error_code"]) == ("failed", code)
    assert "draft" not in view and "content" not in view
    assert service.writes() == []


def test_audit_failure_at_start_stops_the_workflow() -> None:
    service = FakeService()
    service.failures["record_workflow_event"] = [MCPConnectionError("x")]
    view = asyncio.run(_start(service))

    assert (view["status"], view["error_code"]) == ("failed", "audit_unavailable")
    assert "get_record" not in service.names()


# ---- resume paths -------------------------------------------------------------------

def test_approve_saves_exactly_the_reviewed_content_once() -> None:
    service = FakeService()

    async def scenario():
        view = await _start(service)
        return view, await _resume(service, view, _decision())

    paused, done = asyncio.run(scenario())

    assert done["status"] == "saved"
    assert (done["note_id"], done["version"], done["approval_id"]) == ("note-1", 1, "approval-1")
    assert service.writes() == ["approve_note", "save_note"]
    approve_args = dict(service.calls)["approve_note"]
    save_args = dict(service.calls)["save_note"]
    assert approve_args[3] == save_args[3] == paused["content"]


def test_workflow_never_confirms_review_on_the_doctors_behalf() -> None:
    service = FakeService()

    async def scenario():
        view = await _start(service)
        return await _resume(service, view, _decision(review_confirmed=False))

    view = asyncio.run(scenario())

    assert view["status"] == "awaiting_review"
    assert view["refusal_code"] == "REVIEW_NOT_CONFIRMED"
    assert service.writes() == []


def test_review_findings_need_exact_acknowledgement() -> None:
    service = FakeService()

    async def scenario():
        paused = await _start(service, extra_segments=[DENIES_ALLERGIES])
        refused = await _resume(service, paused, _decision())
        saved = await _resume(service, refused, _decision(acknowledged_finding_ids=_review_ids(paused)))
        return paused, refused, saved

    paused, refused, saved = asyncio.run(scenario())

    assert paused["report"]["decision"] == "needs_review"
    assert refused["refusal_code"] == "ACKNOWLEDGEMENT_MISMATCH"
    assert saved["status"] == "saved"
    assert service.writes() == ["approve_note", "save_note"]


def test_edit_is_validated_again_and_needs_a_fresh_approval() -> None:
    service = FakeService()

    async def scenario():
        paused = await _start(service, extra_segments=[DENIES_ALLERGIES])
        draft = paused["draft"]
        draft["management_plan"] = {"status": "documented", "statements": [{
            "kind": "text", "provenance": "clinician_authored", "text": "Safety-net advice given"}]}
        edited = await _resume(service, paused, ReviewDecision(action="edit", draft=draft))
        stale = await _resume(service, edited, _decision(acknowledged_finding_ids=[]))
        return paused, edited, stale

    paused, edited, stale = asyncio.run(scenario())

    assert edited["status"] == "awaiting_review"
    assert edited["content"]["management_plan"] == "Safety-net advice given"
    assert edited["report"]["findings"] != paused["report"]["findings"]
    assert stale["refusal_code"] == "ACKNOWLEDGEMENT_MISMATCH"
    assert service.writes() == []


def test_edit_that_introduces_a_block_stops_the_workflow() -> None:
    service = FakeService()

    async def scenario():
        paused = await _start(service)
        draft = paused["draft"]
        draft["assessment"] = {"status": "documented", "statements": [{
            "kind": "diagnosis", "provenance": "ai_generated", "term": "Pneumonia",
            "certainty": "confirmed",
            "evidence": [{"source_id": "s1", "quote": "chest x-ray confirms pneumonia"}]}]}
        return await _resume(service, paused, ReviewDecision(action="edit", draft=draft))

    view = asyncio.run(scenario())

    assert view["status"] == "blocked"
    assert service.audit_actions()[-1] == "workflow.blocked"
    assert service.writes() == []


def test_invalid_edit_returns_to_review() -> None:
    service = FakeService()

    async def scenario():
        paused = await _start(service)
        return await _resume(service, paused, ReviewDecision(action="edit", draft={"bad": 1}))

    view = asyncio.run(scenario())

    assert (view["status"], view["refusal_code"]) == ("awaiting_review", "INVALID_EDIT")


def test_note_edit_with_follow_up_content_is_rejected() -> None:
    service = FakeService()

    async def scenario():
        paused = await _start(service)
        wrong = ReviewDecision(action="edit", follow_up={"follow_up_type": "Review"})
        return await _resume(service, paused, wrong)

    view = asyncio.run(scenario())

    assert (view["status"], view["refusal_code"]) == ("awaiting_review", "INVALID_EDIT")
    assert service.writes() == []


def test_reject_writes_nothing_and_is_audited() -> None:
    service = FakeService()

    async def scenario():
        paused = await _start(service)
        return await _resume(service, paused, ReviewDecision(action="reject"))

    view = asyncio.run(scenario())

    assert view["status"] == "rejected"
    assert service.writes() == []
    assert service.audit_actions() == ["workflow.started", "workflow.rejected"]


# ---- ownership, finished threads, concurrency ----------------------------------------

def test_other_clinician_cannot_view_or_resume() -> None:
    service = FakeService()
    other = ClinicianIdentity(user_id=uuid4())

    async def scenario():
        paused = await _start(service)
        with pytest.raises(runner.WorkflowForbiddenError):
            await runner.get_workflow(other, paused["thread_id"])
        with pytest.raises(runner.WorkflowForbiddenError):
            await runner.resume_workflow(context(service), other, paused["thread_id"], _decision())

    asyncio.run(scenario())
    assert service.writes() == []


def test_finished_workflow_cannot_be_resumed_again() -> None:
    service = FakeService()

    async def scenario():
        paused = await _start(service)
        await _resume(service, paused, _decision())
        with pytest.raises(runner.WorkflowNotAwaitingReviewError):
            await _resume(service, paused, _decision())

    asyncio.run(scenario())
    assert service.writes() == ["approve_note", "save_note"]


def test_unknown_thread_is_not_found() -> None:
    with pytest.raises(runner.WorkflowNotFoundError):
        asyncio.run(runner.get_workflow(CLINICIAN, "no-such-thread"))


def test_parallel_resumes_create_only_one_approval() -> None:
    service = FakeService()

    async def scenario():
        paused = await _start(service)
        return await asyncio.gather(
            _resume(service, paused, _decision()), _resume(service, paused, _decision()),
            return_exceptions=True,
        )

    results = asyncio.run(scenario())

    assert sum(isinstance(r, dict) and r["status"] == "saved" for r in results) == 1
    assert any(isinstance(r, (runner.WorkflowBusyError, runner.WorkflowNotAwaitingReviewError))
               for r in results)
    assert service.writes() == ["approve_note", "save_note"]


# ---- failures after approval ---------------------------------------------------------

def _approve_with(service: FakeService, consumed: dict | None = None) -> dict:
    async def scenario():
        paused = await _start(service)
        return await _resume(service, paused, _decision(), consumed=consumed)

    return asyncio.run(scenario())


def test_approval_failure_never_saves() -> None:
    service = FakeService()
    service.failures["approve_note"] = [MCPToolExecutionError("x")]
    view = _approve_with(service)

    assert (view["status"], view["error_code"]) == ("failed", "approval_failed")
    assert service.writes() == ["approve_note"]


def test_save_timeout_is_reconciled_when_the_approval_was_consumed() -> None:
    service = FakeService()
    service.failures["save_note"] = [MCPRequestTimeoutError("x")]
    view = _approve_with(service, consumed={"clinical_note_id": "note-9", "version": 2})

    assert (view["status"], view["note_id"], view["version"]) == ("saved", "note-9", 2)
    assert service.writes().count("save_note") == 1


def test_save_timeout_without_consumption_is_unconfirmed_and_not_retried() -> None:
    service = FakeService()
    service.failures["save_note"] = [MCPConnectionError("x")]
    view = _approve_with(service, consumed=None)

    assert (view["status"], view["error_code"]) == ("save_unconfirmed", "save_outcome_unknown")
    assert service.writes() == ["approve_note", "save_note"]


def test_save_rejected_by_server_is_failed() -> None:
    service = FakeService()
    service.failures["save_note"] = [MCPToolExecutionError("x")]
    view = _approve_with(service, consumed=None)

    assert (view["status"], view["error_code"]) == ("failed", "save_rejected")


# ---- signed notes are locked -------------------------------------------------------

def test_locked_consultation_cannot_start_a_new_note() -> None:
    service = FakeService()
    ctx = context(service, signed=True)

    with pytest.raises(runner.ConsultationNoteLockedError):
        asyncio.run(runner.start_note_workflow(ctx, CLINICIAN, CONSULTATION_ID, _request()))

    assert service.calls == []  # nothing generated, read, or audited


def test_unknown_lock_state_fails_closed() -> None:
    service = FakeService()
    ctx = context(service)

    async def broken(consultation_id) -> bool:
        raise RuntimeError("database unreachable")

    ctx = type(ctx)(service=ctx.service, find_consumed_approval=ctx.find_consumed_approval,
                    has_signed_note=broken)

    with pytest.raises(runner.NoteLockUnknownError):
        asyncio.run(runner.start_note_workflow(ctx, CLINICIAN, CONSULTATION_ID, _request()))
    assert service.calls == []


def test_paused_draft_cannot_be_approved_after_another_note_was_signed() -> None:
    service = FakeService()

    async def scenario():
        view = await _start(service)
        # Meanwhile a note for this consultation was signed (e.g. in another tab).
        return await runner.resume_workflow(
            context(service, signed=True), CLINICIAN, view["thread_id"], _decision()
        )

    done = asyncio.run(scenario())

    assert done["status"] == "failed"
    assert done["error_code"] == "note_locked"
    assert service.writes() == []
