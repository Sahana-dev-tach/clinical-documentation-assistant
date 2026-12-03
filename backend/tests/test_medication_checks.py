"""Medication change guardrails: evidence, actions, details, allergies. Synthetic data."""

from typing import Any

import pytest

from app.guardrails.medication_checks import allergy_match
from app.guardrails.pipeline import run_medication_guardrails
from app.guardrails.result import Decision, FindingCode as C
from app.schemas.clinical_context import SourceSegment
from app.schemas.clinical_note import MedicationChange
from tests.synthetic_clinical import METFORMIN, PATIENT_ID, record

SEGMENTS = (
    SourceSegment(id="s1", text="I take metformin 500 mg twice daily."),
    SourceSegment(id="s2", text="Start amoxicillin 500 mg oral three times daily for 5 days."),
    SourceSegment(id="s3", text="Increase metformin to 1 g twice daily."),
    SourceSegment(id="s4", text="Stop metformin."),
    SourceSegment(id="s5", text="We talked about trying ibuprofen if the pain gets worse."),
    SourceSegment(id="s6", text="Start naproxen."),
)
PENICILLIN = {"status": "known_allergy", "substance": "Penicillin", "reaction": "Nausea", "severity": None}
NKA = {"status": "no_known_allergies", "substance": None, "reaction": None, "severity": None}


def change(**fields: Any) -> MedicationChange:
    values = {"provenance": "ai_generated"}
    values.update(fields)
    return MedicationChange.model_validate(values)


def amoxicillin(**overrides: Any) -> MedicationChange:
    return change(**{"action": "new", "name": "Amoxicillin", "dose": "500 mg", "route": "oral",
                     "frequency": "three times daily", "duration": "5 days",
                     "evidence": [{"source_id": "s2", "quote": "Start amoxicillin 500 mg oral three times daily for 5 days"}],
                     **overrides})


def run(changes, *, allergies=None, medications=None):
    report, conflicts = run_medication_guardrails(
        changes=changes, segments=SEGMENTS, patient_id=PATIENT_ID,
        record=record(allergies=[NKA] if allergies is None else allergies,
                      medications=[METFORMIN] if medications is None else medications))
    return report, {(f.code, f.severity.value) for f in report.findings}, conflicts


# ---- extraction shapes -------------------------------------------------------------------

def test_supported_new_prescription_only_reports_unchecked_interactions() -> None:
    report, findings, conflicts = run([amoxicillin()])
    assert report.decision == Decision.PASS
    assert findings == {(C.MEDICATION_INTERACTIONS_NOT_CHECKED, "info")}
    assert conflicts == []


def test_existing_medication_is_confirmed_from_the_record() -> None:
    existing = change(action="existing", name="Metformin", record_source_id="record.medications.0",
                      evidence=[{"source_id": "s1", "quote": "I take metformin 500 mg twice daily"}])
    report, findings, _ = run([existing])
    assert report.decision == Decision.PASS
    assert findings == set()  # nothing is prescribed, so no interaction note either


def test_dose_change_is_supported_by_the_change_wording() -> None:
    increase = change(action="change", name="Metformin", record_source_id="record.medications.0",
                      dose="1 g", frequency="twice daily", route="oral",
                      evidence=[{"source_id": "s3", "quote": "Increase metformin to 1 g twice daily"}])
    report, findings, _ = run([increase])
    assert report.decision == Decision.PASS, findings


def test_discontinued_medication_needs_stop_wording_and_a_record_match() -> None:
    stop = change(action="discontinue", name="Metformin", record_source_id="record.medications.0",
                  evidence=[{"source_id": "s4", "quote": "Stop metformin"}])
    assert run([stop])[0].decision == Decision.PASS
    not_recorded = change(action="discontinue", name="Ramipril", record_source_id="record.medications.0",
                          evidence=[{"source_id": "s4", "quote": "Stop metformin"}])
    assert (C.MEDICATION_NOT_IN_RECORD, "block") in run([not_recorded])[1]


def test_a_medication_only_mentioned_is_not_a_new_prescription() -> None:
    mentioned = change(action="new", name="Ibuprofen", dose="400 mg", frequency="three times daily",
                       route="oral", evidence=[{"source_id": "s5", "quote": "trying ibuprofen"}])
    _, findings, _ = run([mentioned])
    assert (C.MEDICATION_ACTION_NOT_SUPPORTED, "block") in findings
    assert (C.MEDICATION_ATTRIBUTE_UNSUPPORTED, "block") in findings  # dose was never said


@pytest.mark.parametrize(("missing", "path_part"), [
    ({"dose": None}, "dose"), ({"frequency": None}, "frequency")])
def test_missing_dose_or_frequency_blocks_saving(missing, path_part) -> None:
    report, findings, _ = run([amoxicillin(**missing)])
    assert (C.MEDICATION_DETAILS_INCOMPLETE, "block") in findings
    assert any(f.field_path.endswith(path_part) for f in report.findings
               if f.code == C.MEDICATION_DETAILS_INCOMPLETE)


def test_missing_route_needs_review_and_missing_duration_is_information() -> None:
    _, findings, _ = run([amoxicillin(route=None, duration=None)])
    assert (C.MEDICATION_ROUTE_NOT_STATED, "needs_review") in findings
    assert (C.MEDICATION_DURATION_NOT_STATED, "info") in findings


def test_multiple_medications_are_checked_separately() -> None:
    stop = change(action="discontinue", name="Metformin", record_source_id="record.medications.0",
                  evidence=[{"source_id": "s4", "quote": "Stop metformin"}])
    report, _, _ = run([amoxicillin(), stop])
    assert report.decision == Decision.PASS
    assert {f.field_path for f in report.findings} == {"medication_changes"}


def test_unsupported_details_block_ai_text_but_need_review_for_clinician_text() -> None:
    _, ai, _ = run([amoxicillin(dose="1 g")])
    _, clinician, _ = run([amoxicillin(dose="1 g", provenance="clinician_authored")])
    assert (C.MEDICATION_ATTRIBUTE_UNSUPPORTED, "block") in ai
    assert (C.MEDICATION_ATTRIBUTE_UNSUPPORTED, "needs_review") in clinician


def test_dates_must_be_confirmed() -> None:
    _, findings, _ = run([amoxicillin(start_date="2026-11-26")])
    assert (C.MEDICATION_DATE_UNVERIFIED, "needs_review") in findings


# ---- allergies ---------------------------------------------------------------------------

def test_penicillin_allergy_flags_amoxicillin_and_keeps_the_recorded_reaction() -> None:
    report, findings, conflicts = run([amoxicillin()], allergies=[PENICILLIN])
    assert report.decision == Decision.NEEDS_REVIEW
    assert (C.MEDICATION_ALLERGY_CONFLICT, "needs_review") in findings
    assert conflicts == [{
        "change_index": 0, "medication": "Amoxicillin", "allergy_substance": "Penicillin",
        "reaction": "Nausea", "severity": None, "match": "same_class", "drug_class": "penicillins",
    }]


def test_same_substance_allergy_is_flagged() -> None:
    naproxen = change(action="new", name="Naproxen", dose="250 mg", frequency="twice daily",
                      route="oral", evidence=[{"source_id": "s6", "quote": "Start naproxen"}])
    allergy = {"status": "known_allergy", "substance": "Naproxen", "reaction": None, "severity": None}
    _, _, conflicts = run([naproxen], allergies=[allergy])
    assert conflicts[0]["match"] == "same_substance" and conflicts[0]["reaction"] is None


def test_conflicting_allergy_entries_flag_the_conflict_and_unknown_status() -> None:
    _, findings, conflicts = run([amoxicillin()], allergies=[PENICILLIN, NKA])
    assert (C.MEDICATION_ALLERGY_CONFLICT, "needs_review") in findings
    assert (C.MEDICATION_ALLERGY_STATUS_UNKNOWN, "needs_review") in findings
    assert len(conflicts) == 1


@pytest.mark.parametrize("allergies", [
    [],                                                                          # no rows at all
    [{"status": "unknown", "substance": None, "reaction": None, "severity": None}],
    [{"status": "not_documented", "substance": None, "reaction": None, "severity": None}],
])
def test_unknown_or_missing_allergy_information_needs_review(allergies) -> None:
    report, findings, conflicts = run([amoxicillin()], allergies=allergies)
    assert (C.MEDICATION_ALLERGY_STATUS_UNKNOWN, "needs_review") in findings
    assert report.decision == Decision.NEEDS_REVIEW and conflicts == []


def test_discontinuing_a_medication_needs_no_allergy_check() -> None:
    stop = change(action="discontinue", name="Metformin", record_source_id="record.medications.0",
                  evidence=[{"source_id": "s4", "quote": "Stop metformin"}])
    _, findings, _ = run([stop], allergies=[])
    assert all(code != C.MEDICATION_ALLERGY_STATUS_UNKNOWN for code, _ in findings)


@pytest.mark.parametrize(("medication", "substance", "expected"), [
    ("Amoxicillin", "Penicillin", ("same_class", "penicillins")),
    ("Co-amoxiclav", "penicillin", ("same_class", "penicillins")),
    ("Ibuprofen", "Ibuprofen", ("same_substance", None)),
    ("Naproxen", "Ibuprofen", ("same_class", "nsaids")),
    ("Paracetamol", "Penicillin", None),
    ("Cetirizine", "Latex", None),
])
def test_allergy_matching(medication, substance, expected) -> None:
    assert allergy_match(medication, substance) == expected
