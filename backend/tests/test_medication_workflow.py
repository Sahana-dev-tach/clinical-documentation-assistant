"""Medication changes in the note workflow: review, separate approval, persistence order,
and uncertain outcomes. Offline (FakeService); synthetic data only."""

import asyncio
from typing import Any

import pytest

from app.core.dev_identity import ClinicianIdentity
from app.mcp_client.client import MCPConnectionError, MCPRequestTimeoutError
from app.schemas.clinical_note import GeneratedNote
from app.workflows import runner
from app.workflows.common.state import ReviewDecision
from app.workflows.note.nodes import generate_note as generate_note_node
from app.workflows.note.state import StartNoteWorkflowRequest
from tests.mock_note_generator import generate_draft
from tests.synthetic_clinical import CLINICIAN_ID, CONSULTATION_ID, PATIENT_ID, SEGMENTS, record
from tests.workflow_fakes import FakeService, context

CLINICIAN = ClinicianIdentity(user_id=CLINICIAN_ID)
PENICILLIN = {"status": "known_allergy", "substance": "Penicillin", "reaction": "Nausea", "severity": None}
RAMIPRIL = {"id": "9b0f0c8e-2b7d-4f4e-9c55-0000000000aa", "name": "Ramipril", "dose": "5 mg",
            "route": "oral", "frequency": "once daily", "status": "current"}
STOP_RAMIPRIL_TEXT = {"id": "s9", "text": "Stop ramipril."}

AMOXICILLIN = {
    "action": "new", "name": "Amoxicillin", "dose": "500 mg", "route": "oral",
    "frequency": "three times daily", "duration": "5 days", "provenance": "ai_generated",
    "evidence": [{"source_id": "s2", "quote": "Started amoxicillin 500 mg oral three times daily for 5 days"}],
}
STOP_RAMIPRIL = {
    "action": "discontinue", "name": "Ramipril", "record_source_id": "record.medications.0",
    "provenance": "ai_generated", "evidence": [{"source_id": "s9", "quote": "Stop ramipril"}],
}


@pytest.fixture
def extract(monkeypatch: pytest.MonkeyPatch):
    """Make the (offline) generator also return the given medication changes."""
    chosen: dict[str, list] = {"changes": []}

    async def generate(segments, facts, settings=None):
        draft = generate_draft(segments, facts)
        return GeneratedNote.model_validate({**draft.model_dump(mode="json"),
                                             "medication_changes": chosen["changes"]})

    monkeypatch.setattr(generate_note_node, "generate_note_draft", generate)
    return chosen


def _ids(report: dict) -> list[str]:
    return [f["id"] for f in report["findings"] if f["severity"] == "needs_review"]


def _approve(view: dict, **overrides: Any) -> ReviewDecision:
    fields = {"action": "approve", "review_confirmed": True,
              "acknowledged_finding_ids": _ids(view["report"]),
              "medications_confirmed": True,
              "acknowledged_medication_finding_ids": _ids(view["medication_report"])}
    fields.update(overrides)
    return ReviewDecision.model_validate(fields)


async def _start(service: FakeService, segments=(), consumed=None) -> dict:
    request = StartNoteWorkflowRequest(
        patient_id=PATIENT_ID, source_segments=[s.model_dump() for s in SEGMENTS] + list(segments))
    return await runner.start_note_workflow(context(service, consumed), CLINICIAN, CONSULTATION_ID, request)


async def _resume(service: FakeService, view: dict, decision: ReviewDecision, consumed=None) -> dict:
    return await runner.resume_workflow(context(service, consumed), CLINICIAN, view["thread_id"], decision)


def test_extracted_medications_are_shown_for_review_without_writing(extract) -> None:
    extract["changes"] = [AMOXICILLIN]
    service = FakeService(record(allergies=[PENICILLIN]))
    view = asyncio.run(_start(service))

    assert view["status"] == "awaiting_review"
    assert [c["name"] for c in view["medication_changes"]] == ["Amoxicillin"]
    assert view["medication_report"]["decision"] == "needs_review"
    assert view["medication_conflicts"][0]["reaction"] == "Nausea"
    assert "Amoxicillin" not in str(view["content"])  # the note text is unchanged
    assert service.writes() == []


def test_allergy_conflict_must_be_acknowledged_before_anything_is_saved(extract) -> None:
    extract["changes"] = [AMOXICILLIN]
    service = FakeService(record(allergies=[PENICILLIN]))

    async def scenario():
        view = await _start(service)
        not_confirmed = await _resume(service, view, _approve(view, medications_confirmed=False))
        no_ack = await _resume(service, view, _approve(view, acknowledged_medication_finding_ids=[]))
        done = await _resume(service, view, _approve(view))
        return not_confirmed, no_ack, done

    not_confirmed, no_ack, done = asyncio.run(scenario())
    assert not_confirmed["refusal_code"] == "MEDICATION_REVIEW_NOT_CONFIRMED"
    assert no_ack["refusal_code"] == "MEDICATION_ACKNOWLEDGEMENT_MISMATCH"
    assert done["status"] == "saved" and done["medication_status"] == "saved"
    assert service.writes() == ["approve_note", "save_note", "approve_medications", "save_medications"]
    payload = next(args for name, args in service.calls if name == "save_medications")[3]
    assert payload == [{"action": "new", "medication_id": None, "name": "Amoxicillin",
                        "strength": None, "dose": "500 mg", "route": "oral",
                        "frequency": "three times daily", "duration": "5 days",
                        "start_date": None, "end_date": None}]


def test_a_medication_block_refuses_approval_until_the_doctor_fixes_it(extract) -> None:
    extract["changes"] = [{**AMOXICILLIN, "frequency": None}]
    service = FakeService(record(allergies=[PENICILLIN]))

    async def scenario():
        view = await _start(service)
        refused = await _resume(service, view, _approve(view))
        fixed = {**AMOXICILLIN, "provenance": "clinician_authored"}
        edited = await _resume(service, view, ReviewDecision(action="edit", medication_changes=[fixed]))
        done = await _resume(service, edited, _approve(edited))
        return view, refused, edited, done

    view, refused, edited, done = asyncio.run(scenario())
    assert view["status"] == "awaiting_review"  # a medication BLOCK does not end the workflow
    assert view["medication_report"]["decision"] == "block"
    assert refused["refusal_code"] == "MEDICATION_BLOCKING_FINDINGS"
    assert edited["medication_report"]["decision"] == "needs_review"  # revalidated after the edit
    assert done["medication_status"] == "saved"


def test_rejecting_an_extracted_medication_saves_only_the_note(extract) -> None:
    extract["changes"] = [AMOXICILLIN]
    service = FakeService(record(allergies=[PENICILLIN]))

    async def scenario():
        view = await _start(service)
        edited = await _resume(service, view, ReviewDecision(action="edit", medication_changes=[]))
        return edited, await _resume(service, edited, _approve(edited))

    edited, done = asyncio.run(scenario())
    assert edited["medication_changes"] == []
    assert "workflow.medication_rejected" in service.audit_actions()
    assert done["status"] == "saved" and done.get("medication_status") is None
    assert service.writes() == ["approve_note", "save_note"]


def test_discontinuation_targets_the_recorded_row(extract) -> None:
    extract["changes"] = [STOP_RAMIPRIL]
    service = FakeService(record(medications=[RAMIPRIL], allergies=[PENICILLIN]))

    async def scenario():
        view = await _start(service, segments=[STOP_RAMIPRIL_TEXT])
        return await _resume(service, view, _approve(view))

    done = asyncio.run(scenario())
    assert done["medication_status"] == "saved"
    payload = next(args for name, args in service.calls if name == "approve_medications")[3]
    assert payload[0]["action"] == "discontinue"
    assert payload[0]["medication_id"] == RAMIPRIL["id"]


def test_existing_medication_only_writes_nothing_for_medications(extract) -> None:
    extract["changes"] = [{"action": "existing", "name": "Ramipril",
                           "record_source_id": "record.medications.0", "provenance": "ai_generated"}]
    service = FakeService(record(medications=[RAMIPRIL], allergies=[PENICILLIN]))

    async def scenario():
        view = await _start(service)
        return await _resume(service, view, _approve(view))

    done = asyncio.run(scenario())
    assert done["status"] == "saved"
    assert service.writes() == ["approve_note", "save_note"]


def test_unknown_medication_save_outcome_is_not_retried(extract) -> None:
    extract["changes"] = [AMOXICILLIN]
    service = FakeService(record(allergies=[PENICILLIN]))
    service.failures["save_medications"] = [MCPRequestTimeoutError("timeout")]

    async def scenario():
        view = await _start(service)
        done = await _resume(service, view, _approve(view))
        with pytest.raises(runner.WorkflowNotAwaitingReviewError):
            await _resume(service, view, _approve(view))
        return done

    done = asyncio.run(scenario())
    assert done["status"] == "saved"  # the note itself was confirmed
    assert done["medication_status"] == "save_unconfirmed"
    assert done["medication_error_code"] == "save_outcome_unknown"
    assert service.writes().count("save_medications") == 1


def test_lost_medication_save_response_is_reconciled(extract) -> None:
    extract["changes"] = [AMOXICILLIN]
    service = FakeService(record(allergies=[PENICILLIN]))
    service.failures["save_medications"] = [MCPConnectionError("lost")]
    consumed = {"consumed": True, "clinical_note_id": None, "follow_up_request_id": None}

    async def scenario():
        view = await _start(service, consumed=consumed)
        return await _resume(service, view, _approve(view), consumed=consumed)

    assert asyncio.run(scenario())["medication_status"] == "saved"


def test_medication_approval_failure_keeps_the_saved_note(extract) -> None:
    extract["changes"] = [AMOXICILLIN]
    service = FakeService(record(allergies=[PENICILLIN]))
    service.failures["approve_medications"] = [MCPConnectionError("down")]

    async def scenario():
        view = await _start(service)
        return await _resume(service, view, _approve(view))

    done = asyncio.run(scenario())
    assert done["status"] == "saved"
    assert (done["medication_status"], done["medication_error_code"]) == ("failed", "approval_failed")
    assert "save_medications" not in service.writes()


def test_invalid_medication_edit_is_refused(extract) -> None:
    extract["changes"] = [AMOXICILLIN]
    service = FakeService(record(allergies=[PENICILLIN]))

    async def scenario():
        view = await _start(service)
        bad = ReviewDecision(action="edit", medication_changes=[{"action": "prescribe", "name": "X"}])
        return await _resume(service, view, bad)

    assert asyncio.run(scenario())["refusal_code"] == "INVALID_EDIT"
