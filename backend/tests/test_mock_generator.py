"""Step 2: the mock generator copies, never invents, and passes existing guardrails."""

from typing import Any

from app.guardrails.context import build_clinical_facts
from app.guardrails.pipeline import run_note_guardrails
from app.guardrails.result import Decision, FindingCode
from app.schemas.clinical_context import SourceSegment
from tests.mock_note_generator import generate_draft
from tests.synthetic_clinical import METFORMIN, PATIENT_ID, SEGMENTS, record

NKA = {"status": "no_known_allergies", "substance": None, "reaction": None, "severity": None}
KNOWN = {"status": "known_allergy", "substance": "Synthetic substance", "reaction": "rash",
         "severity": None}


def _generate(segments=SEGMENTS, **record_kwargs: Any):
    patient_record = record(**record_kwargs)
    facts, _ = build_clinical_facts(patient_record, expected_patient_id=PATIENT_ID)
    draft = generate_draft(segments, facts)
    outcome = run_note_guardrails(draft=draft, segments=segments, record=patient_record,
                                  patient_id=PATIENT_ID)
    return draft, outcome


def _codes(outcome) -> set[FindingCode]:
    return {f.code for f in outcome.report.findings}


def test_generated_draft_passes_guardrails_and_quotes_every_sentence() -> None:
    draft, outcome = _generate()

    assert outcome.report.decision == Decision.PASS
    history = draft.history_of_presenting_complaint.statements
    assert [s.text for s in history][:2] == ["Patient reports a dry cough for three days", "No fever"]
    assert all(s.evidence[0].quote == s.text for s in history)


def test_unknown_allergy_status_is_never_written_as_no_known_allergies() -> None:
    draft, outcome = _generate()

    assert draft.allergies.status == "not_documented"
    assert "No known allergies" not in str(outcome.content)


def test_recorded_nka_becomes_structured_absence() -> None:
    draft, outcome = _generate(allergies=[NKA])

    assert draft.allergies.statements[0].kind == "absence"
    assert outcome.content["allergies"] == "No known allergies."
    assert outcome.report.decision == Decision.PASS


def test_known_allergy_is_cited_from_the_record() -> None:
    draft, outcome = _generate(allergies=[KNOWN])

    statement = draft.allergies.statements[0]
    assert statement.evidence[0].source_id == "record.allergies.0"
    assert outcome.report.decision == Decision.PASS


def test_consultation_only_allergy_absence_needs_review() -> None:
    segments = SEGMENTS + (SourceSegment(id="s5", text="Patient denies any allergies."),)

    draft, outcome = _generate(segments)

    assert draft.allergies.statements[0].kind == "absence"
    assert outcome.report.decision == Decision.NEEDS_REVIEW
    assert FindingCode.ALLERGY_ABSENCE_FROM_CONSULTATION_ONLY in _codes(outcome)


def test_record_medications_are_copied_with_record_attributes() -> None:
    draft, outcome = _generate(medications=[METFORMIN])

    medication = draft.current_medications.statements[0]
    assert (medication.name, medication.dose, medication.route, medication.frequency) == (
        "Metformin", "500 mg", "oral", "twice daily")
    assert outcome.report.decision == Decision.PASS


def test_unknown_status_medication_is_surfaced_for_review() -> None:
    _, outcome = _generate(medications=[{**METFORMIN, "status": "unknown"}])

    assert FindingCode.MEDICATION_RECORD_STATUS_UNKNOWN in _codes(outcome)


def test_contradiction_with_record_is_kept_so_guardrails_block_it() -> None:
    segments = SEGMENTS + (SourceSegment(id="s5", text="Not taking any regular medications."),)

    draft, outcome = _generate(segments, medications=[METFORMIN])

    kinds = [s.kind for s in draft.current_medications.statements]
    assert kinds == ["medication", "absence"]
    assert outcome.report.decision == Decision.BLOCK
    assert FindingCode.ABSENCE_CONFLICTS_WITH_RECORD in _codes(outcome)


def test_unknown_conditions_mark_history_section_uncertain() -> None:
    draft, _ = _generate(conditions=[{"name": "Synthetic unclear condition", "status": "unknown"}])

    assert draft.relevant_medical_history.status == "uncertain"


def test_long_sentences_are_chunked_and_still_supported() -> None:
    long_text = " ".join(["synthetic cough detail"] * 60)
    segments = (SourceSegment(id="s1", text=long_text),)

    draft, outcome = _generate(segments)

    assert all(len(s.text) <= 500 for s in draft.history_of_presenting_complaint.statements)
    assert outcome.report.decision == Decision.PASS


def test_generation_is_deterministic() -> None:
    assert _generate()[0] == _generate()[0]
