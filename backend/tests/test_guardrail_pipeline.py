"""Step 8: pipeline ordering, fail-closed behaviour, approval gate, and trace privacy."""

from collections.abc import Generator
from uuid import uuid4

import langsmith
import pytest

from app.core.tracing import build_langsmith_client, configure_tracing
from app.guardrails import pipeline
from app.guardrails.approval_gate import ApprovalRefused, RefusalCode, check_approval
from app.guardrails.pipeline import run_note_guardrails
from app.guardrails.result import Decision, FindingCode
from tests.synthetic_clinical import PATIENT_ID, SEGMENTS, record, supported_draft
from tests.test_tracing import RecordingSession, _settings


def _run(**overrides):
    kwargs = {"draft": supported_draft(), "segments": SEGMENTS, "record": record(),
              "patient_id": PATIENT_ID} | overrides
    return run_note_guardrails(**kwargs)


def test_supported_draft_passes_and_renders_content() -> None:
    outcome = _run()

    assert outcome.report.decision == Decision.PASS
    assert outcome.content["assessment"] == "Suspected: Pneumonia"


def test_patient_mismatch_blocks_and_skips_output_checks() -> None:
    outcome = _run(record=record(patient_id=uuid4()))

    assert [f.code for f in outcome.report.findings] == [FindingCode.PATIENT_RECORD_MISMATCH]
    assert outcome.report.decision == Decision.BLOCK


def test_failing_check_blocks_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*args, **kwargs):
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(pipeline, "check_note", broken)
    outcome = _run()

    assert outcome.report.decision == Decision.BLOCK
    assert [f.code for f in outcome.report.findings] == [FindingCode.GUARDRAIL_CHECK_FAILED]


def test_report_contains_codes_not_clinical_text() -> None:
    report_json = _run(record=record(allergies=[{"status": "known_allergy",
        "substance": "Synthetic substance", "reaction": None, "severity": None}])).report.model_dump_json()

    for segment in SEGMENTS:
        assert segment.text not in report_json
    assert "Synthetic substance" not in report_json
    assert "KNOWN_ALLERGIES_NOT_DOCUMENTED" in report_json


# ---- approval gate ----------------------------------------------------------------------

def _review_report():
    return _run(record=record(allergies=[{"status": "known_allergy",
        "substance": "Synthetic substance", "reaction": None, "severity": None}])).report


def test_gate_requires_confirmed_review() -> None:
    with pytest.raises(ApprovalRefused) as refused:
        check_approval(_run().report, review_confirmed=False, acknowledged_finding_ids=[])
    assert refused.value.code == RefusalCode.REVIEW_NOT_CONFIRMED


def test_gate_refuses_blocking_findings_even_if_acknowledged() -> None:
    report = _run(record=record(patient_id=uuid4())).report
    with pytest.raises(ApprovalRefused) as refused:
        check_approval(report, review_confirmed=True,
                       acknowledged_finding_ids=[f.id for f in report.findings])
    assert refused.value.code == RefusalCode.BLOCKING_FINDINGS


def test_gate_requires_exact_acknowledgement_of_review_findings() -> None:
    report = _review_report()
    assert report.decision == Decision.NEEDS_REVIEW
    for acknowledged in ([], ["0000000000000000"], [*report.review_finding_ids, "extra"]):
        with pytest.raises(ApprovalRefused) as refused:
            check_approval(report, review_confirmed=True, acknowledged_finding_ids=acknowledged)
        assert refused.value.code == RefusalCode.ACKNOWLEDGEMENT_MISMATCH

    check_approval(report, review_confirmed=True,
                   acknowledged_finding_ids=report.review_finding_ids)


def test_clean_report_passes_gate() -> None:
    check_approval(_run().report, review_confirmed=True, acknowledged_finding_ids=[])


# ---- tracing ----------------------------------------------------------------------------

@pytest.fixture
def recording_session() -> Generator[RecordingSession, None, None]:
    session = RecordingSession()
    configure_tracing(_settings(), client=build_langsmith_client(
        _settings(), session=session, auto_batch_tracing=False))
    yield session
    langsmith.configure(client=None, enabled=False, project_name=None, tags=None, metadata=None)


def test_guardrail_trace_contains_decision_and_codes_only(recording_session: RecordingSession) -> None:
    _review_report()

    uploaded = recording_session.uploaded_text()
    assert "guardrails.clinical_note" in uploaded
    assert "KNOWN_ALLERGIES_NOT_DOCUMENTED" in uploaded
    assert "needs_review" in uploaded
    for marker in [*(s.text for s in SEGMENTS), "Synthetic substance", "Pneumonia", "amoxicillin"]:
        assert marker not in uploaded
