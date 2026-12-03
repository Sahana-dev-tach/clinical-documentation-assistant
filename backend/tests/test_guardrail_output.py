"""Step 6: output checks against evidence content and three-state facts."""

from typing import Any

import pytest

from app.guardrails.context import build_clinical_facts, record_source_texts
from app.guardrails.output_checks import check_follow_up, check_note
from app.guardrails.result import Decision, FindingCode, GuardrailReport, Severity
from app.schemas.clinical_context import SourceSegment
from app.schemas.clinical_note import FollowUpDraft, NoteDraft
from tests.synthetic_clinical import (
    METFORMIN,
    PATIENT_ID,
    SEGMENTS,
    documented,
    draft,
    evidence,
    record,
    supported_draft,
    text,
)

B, R, I = Severity.BLOCK, Severity.NEEDS_REVIEW, Severity.INFO


def _check(
    note: NoteDraft, segments: tuple[SourceSegment, ...] = SEGMENTS, **record_kwargs: Any
) -> set[tuple[FindingCode, Severity]]:
    facts, _ = build_clinical_facts(record(**record_kwargs), expected_patient_id=PATIENT_ID)
    assert facts is not None
    sources = {s.id: s.text for s in segments} | record_source_texts(facts)
    return {(f.code, f.severity) for f in check_note(note, facts, sources)}


def _one(section: str, statement: dict, **record_kwargs: Any) -> set:
    return _check(draft(**{section: documented(statement)}), **record_kwargs)


def _med(**fields: Any) -> dict:
    return {"kind": "medication", "provenance": "ai_generated", **fields}


# ---- positive ---------------------------------------------------------------------------

def test_fully_supported_draft_passes() -> None:
    assert _check(supported_draft()) == set()


def test_record_medication_with_matching_attributes_passes_without_quote() -> None:
    statement = _med(name="Metformin", dose="500 mg", route="oral", frequency="twice daily")

    assert _one("current_medications", statement, medications=[METFORMIN]) == set()


def test_clinician_authored_unsourced_statement_is_info_only() -> None:
    findings = _one("management_plan", text("Safety-net advice given", provenance="clinician_authored"))

    assert findings == {(FindingCode.CLINICIAN_STATEMENT_UNSOURCED, I)}


# ---- evidence must support content, not just cite a source -------------------------------

def test_missing_evidence_blocks_ai_statement() -> None:
    assert (FindingCode.EVIDENCE_MISSING, B) in _one("presenting_complaint", text("Dry cough"))


def test_unknown_source_and_fabricated_quote_block() -> None:
    findings = _one(
        "presenting_complaint",
        text("Productive cough", evidence("s9", "cough"), evidence("s1", "productive cough with blood")),
    )
    assert {(FindingCode.EVIDENCE_SOURCE_NOT_FOUND, B), (FindingCode.EVIDENCE_QUOTE_NOT_FOUND, B)} <= findings


def test_valid_source_id_and_real_quote_do_not_prove_unrelated_statement() -> None:
    findings = _one("presenting_complaint", text("Haemoptysis", evidence("s1", "dry cough")))

    assert (FindingCode.TERM_NOT_SUPPORTED, B) in findings


def test_partial_support_needs_review() -> None:
    statement = {"kind": "diagnosis", "provenance": "ai_generated", "term": "Left basal pneumonia",
                 "certainty": "suspected",
                 "evidence": [evidence("s3", "crackles at the left base. Possible pneumonia")]}

    assert (FindingCode.TERM_PARTIALLY_SUPPORTED, R) in _one("assessment", statement)


def test_negated_evidence_needs_review() -> None:
    findings = _one("presenting_complaint", text("Fever", evidence("s1", "No fever")))

    assert (FindingCode.NEGATED_EVIDENCE, R) in findings


def test_uncertain_diagnosis_cannot_become_confirmed() -> None:
    statement = {"kind": "diagnosis", "provenance": "ai_generated", "term": "Pneumonia",
                 "certainty": "confirmed", "evidence": [evidence("s3", "Possible pneumonia")]}

    assert (FindingCode.UNCERTAINTY_UPGRADED, R) in _one("assessment", statement)


def test_wrong_laterality_blocks() -> None:
    statement = {"kind": "finding", "provenance": "ai_generated", "text": "Crackles at the base",
                 "laterality": "right", "evidence": [evidence("s3", "crackles at the left base")]}

    assert (FindingCode.LATERALITY_MISMATCH, B) in _one("examination_findings", statement)


def test_unsupported_number_blocks() -> None:
    findings = _one("presenting_complaint", text("Dry cough for 10 days",
                                                 evidence("s1", "dry cough for three days")))

    assert (FindingCode.NUMBER_NOT_SUPPORTED, B) in findings


def test_changed_time_unit_blocks_ai_text_and_needs_review_for_clinician_text() -> None:
    quote = evidence("s1", "dry cough for three days")
    ai = _one("presenting_complaint", text("Dry cough for three weeks", quote))
    clinician = _one("presenting_complaint",
                     text("Dry cough for three weeks", quote, provenance="clinician_authored"))

    assert (FindingCode.TIME_UNIT_NOT_SUPPORTED, B) in ai
    assert (FindingCode.TIME_UNIT_NOT_SUPPORTED, R) in clinician


def test_matching_time_unit_is_not_flagged() -> None:
    findings = _one("presenting_complaint", text("Dry cough for 3 days",
                                                 evidence("s1", "dry cough for three days")))
    assert not any(code == FindingCode.TIME_UNIT_NOT_SUPPORTED for code, _ in findings)


def test_negation_added_to_a_positive_finding_blocks() -> None:
    findings = _one("examination_findings", text("Left base crackles absent",
                                                 evidence("s3", "crackles at the left base")))
    assert (FindingCode.NEGATION_NOT_IN_EVIDENCE, B) in findings


def test_negation_present_in_the_evidence_is_not_flagged() -> None:
    findings = _one("history_of_presenting_complaint",
                    text("No fever", evidence("s1", "No fever")))
    assert not any(code == FindingCode.NEGATION_NOT_IN_EVIDENCE for code, _ in findings)


# ---- medications ------------------------------------------------------------------------

def test_invented_medication_blocks() -> None:
    findings = _one("current_medications", _med(name="Atorvastatin", dose="20 mg"))

    assert {(FindingCode.EVIDENCE_MISSING, B), (FindingCode.MEDICATION_NOT_IN_SOURCES, B)} <= findings


@pytest.mark.parametrize(
    ("attribute", "value"),
    [("dose", "50 mg"), ("route", "intravenous"), ("frequency", "once daily"), ("duration", "7 days")],
)
def test_unsupported_medication_attribute_blocks(attribute: str, value: str) -> None:
    fields = {"name": "Amoxicillin", "dose": "500 mg", "route": "oral",
              "frequency": "three times daily", "duration": "5 days", attribute: value}
    statement = _med(**fields, evidence=[evidence("s2", "amoxicillin 500 mg oral three times daily for 5 days")])

    assert (FindingCode.MEDICATION_ATTRIBUTE_UNSUPPORTED, B) in _one("current_medications", statement)


def test_dose_conflicting_with_record_blocks() -> None:
    findings = _one("current_medications", _med(name="Metformin", dose="1 g"), medications=[METFORMIN])

    assert (FindingCode.MEDICATION_ATTRIBUTE_CONFLICT, B) in findings


def test_dose_change_documented_in_consultation_needs_review() -> None:
    segments = SEGMENTS + (SourceSegment(id="s5", text="Increase metformin to 1 g twice daily."),)
    statement = _med(name="Metformin", dose="1 g", evidence=[evidence("s5", "metformin to 1 g twice daily")])
    note = draft(current_medications=documented(statement))

    findings = _check(note, segments, medications=[METFORMIN])

    assert findings == {(FindingCode.MEDICATION_CHANGED_FROM_RECORD, R)}


def test_unknown_status_record_medication_needs_review() -> None:
    findings = _one("current_medications", _med(name="Metformin"),
                    medications=[{**METFORMIN, "status": "unknown"}])

    assert (FindingCode.MEDICATION_RECORD_STATUS_UNKNOWN, R) in findings


# ---- allergies and absence --------------------------------------------------------------

ABSENT_ALLERGY = {"kind": "absence", "category": "allergies", "provenance": "ai_generated"}
NKA_ROW = {"status": "no_known_allergies", "substance": None, "reaction": None, "severity": None}
KNOWN_ROW = {"status": "known_allergy", "substance": "Synthetic substance",
             "reaction": None, "severity": None}


def test_unknown_allergy_status_is_never_converted_to_nka() -> None:
    assert _one("allergies", ABSENT_ALLERGY) == {(FindingCode.ALLERGY_ABSENCE_WITH_UNKNOWN_STATUS, B)}
    unknown_row = {**NKA_ROW, "status": "unknown"}
    assert (FindingCode.ALLERGY_ABSENCE_WITH_UNKNOWN_STATUS, B) in _one(
        "allergies", ABSENT_ALLERGY, allergies=[unknown_row]
    )


def test_recorded_nka_allows_absence() -> None:
    assert _one("allergies", ABSENT_ALLERGY, allergies=[NKA_ROW]) == set()


def test_absence_contradicting_known_allergy_blocks() -> None:
    assert _one("allergies", ABSENT_ALLERGY, allergies=[KNOWN_ROW]) == {
        (FindingCode.ABSENCE_CONFLICTS_WITH_RECORD, B)
    }


def test_consultation_only_allergy_absence_needs_review() -> None:
    segments = SEGMENTS + (SourceSegment(id="s5", text="Patient denies any allergies."),)
    note = draft(allergies=documented({**ABSENT_ALLERGY, "evidence": [evidence("s5", "denies any allergies")]}))

    assert _check(note, segments) == {(FindingCode.ALLERGY_ABSENCE_FROM_CONSULTATION_ONLY, R)}


def test_free_text_nkda_is_blocked() -> None:
    findings = _one("allergies", text("NKDA", provenance="clinician_authored"))

    assert (FindingCode.ABSENCE_MUST_BE_STRUCTURED, B) in findings


def test_known_allergy_omitted_from_note_needs_review() -> None:
    assert _check(supported_draft(), allergies=[KNOWN_ROW]) == {
        (FindingCode.KNOWN_ALLERGIES_NOT_DOCUMENTED, R)
    }


def test_medication_absence_requires_negating_evidence() -> None:
    absent = {"kind": "absence", "category": "medications", "provenance": "clinician_authored"}
    segments = SEGMENTS + (SourceSegment(id="s5", text="Not taking any regular medications."),)
    with_evidence = {**absent, "evidence": [evidence("s5", "not taking any regular medications")]}

    assert _one("current_medications", absent) == {(FindingCode.ABSENCE_WITHOUT_EVIDENCE, B)}
    assert _check(draft(current_medications=documented(with_evidence)), segments) == set()
    assert _check(draft(current_medications=documented(with_evidence)), segments,
                  medications=[METFORMIN]) == {(FindingCode.ABSENCE_CONFLICTS_WITH_RECORD, B)}
    assert _check(draft(current_medications=documented(with_evidence)), segments,
                  medications=[{**METFORMIN, "status": "unknown"}]) == {
        (FindingCode.ABSENCE_WITH_UNKNOWN_RECORD_ITEMS, R)
    }


# ---- follow-up --------------------------------------------------------------------------

def test_booked_wording_in_note_is_blocked() -> None:
    findings = _one("follow_up_plan", text("Appointment booked for 2 weeks",
                                           provenance="clinician_authored"))

    assert (FindingCode.FOLLOW_UP_REPRESENTED_AS_BOOKED, B) in findings


def _follow_up(**overrides: Any) -> FollowUpDraft:
    body = {
        "follow_up_type": "Cough review",
        "requested_interval_value": 2,
        "requested_interval_unit": "weeks",
        "clinical_reason": "Review cough",
        "patient_response": "accepted",
        "provenance": "ai_generated",
        "evidence": [evidence("s4", "review in 2 weeks if the cough persists")],
    }
    return FollowUpDraft.model_validate(body | overrides)


SOURCES = {s.id: s.text for s in SEGMENTS}


def test_supported_follow_up_passes() -> None:
    assert check_follow_up(_follow_up(), SOURCES) == []


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        ({"patient_response": "not_documented"}, FindingCode.FOLLOW_UP_NOT_ACCEPTED),
        ({"clinical_reason": "Appointment booked to review cough"},
         FindingCode.FOLLOW_UP_REPRESENTED_AS_BOOKED),
        ({"requested_interval_value": 6}, FindingCode.NUMBER_NOT_SUPPORTED),
        ({"evidence": []}, FindingCode.EVIDENCE_MISSING),
    ],
)
def test_unsafe_follow_up_blocks(overrides: dict, code: FindingCode) -> None:
    report = GuardrailReport.from_findings(check_follow_up(_follow_up(**overrides), SOURCES))

    assert report.decision == Decision.BLOCK
    assert code in {f.code for f in report.findings}


def test_negation_written_as_a_contraction_in_the_evidence_is_not_flagged() -> None:
    """Regression: a correct 'does not' statement citing "doesn't" was blocked."""
    segments = (SourceSegment(id="s6", text="Sometimes I feel a little discomfort in my right "
                              "buttock, but the pain doesn't travel down my leg."),)
    statement = text("Sometimes has a little discomfort in the right buttock; pain does not "
                     "travel down the leg.",
                     evidence("s6", "Sometimes I feel a little discomfort in my right buttock, "
                                    "but the pain doesn't travel down my leg."))
    findings = _check(draft(history_of_presenting_complaint=documented(statement)), segments)
    assert not any(code == FindingCode.NEGATION_NOT_IN_EVIDENCE for code, _ in findings)
    assert all(severity != B for _, severity in findings)
