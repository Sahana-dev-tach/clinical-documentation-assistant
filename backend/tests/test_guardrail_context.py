"""Step 3: identity check and three-state clinical facts."""

from uuid import uuid4

from app.guardrails.context import build_clinical_facts, record_source_texts
from app.guardrails.result import FindingCode, Severity
from app.schemas.clinical_context import InformationStatus
from tests.synthetic_clinical import METFORMIN, PATIENT_ID, record

PRESENT = InformationStatus.CONFIRMED_PRESENT
ABSENT = InformationStatus.CONFIRMED_ABSENT
UNKNOWN = InformationStatus.UNKNOWN

KNOWN = {"status": "known_allergy", "substance": "Synthetic substance",
         "reaction": "rash", "severity": "mild"}
NKA = {"status": "no_known_allergies", "substance": None, "reaction": None, "severity": None}


def _facts(**kwargs):
    facts, findings = build_clinical_facts(record(**kwargs), expected_patient_id=PATIENT_ID)
    assert facts is not None
    return facts, findings


def test_empty_record_is_unknown_for_every_category_never_absent() -> None:
    facts, findings = _facts()

    assert facts.allergies.status == UNKNOWN
    assert facts.medications.status == UNKNOWN
    assert facts.conditions.status == UNKNOWN
    assert findings == []


def test_known_allergy_is_present_and_nka_is_absent() -> None:
    assert _facts(allergies=[KNOWN])[0].allergies.status == PRESENT
    assert _facts(allergies=[NKA])[0].allergies.status == ABSENT


def test_unknown_and_not_documented_allergies_stay_unknown() -> None:
    for status in ("unknown", "not_documented"):
        facts, _ = _facts(allergies=[{**NKA, "status": status}])
        assert facts.allergies.status == UNKNOWN


def test_conflicting_allergy_records_are_unknown_and_flagged() -> None:
    facts, findings = _facts(allergies=[KNOWN, NKA])

    assert facts.allergies.status == UNKNOWN
    assert [(f.code, f.severity) for f in findings] == [
        (FindingCode.ALLERGY_STATUS_CONFLICT, Severity.NEEDS_REVIEW)
    ]


def test_medication_and_condition_statuses() -> None:
    facts, _ = _facts(
        medications=[METFORMIN, {**METFORMIN, "name": "Synthetic unknown med", "status": "unknown"}],
        conditions=[{"name": "Synthetic resolved condition", "status": "resolved"},
                    {"name": "Synthetic unclear condition", "status": "unknown"}],
    )

    assert facts.medications.status == PRESENT
    assert [i.status for i in facts.medications.items] == [PRESENT, UNKNOWN]
    assert facts.conditions.status == PRESENT
    assert [i.label for i in facts.conditions.unknown_items] == ["Synthetic unclear condition"]


def test_only_unknown_medications_leave_category_unknown() -> None:
    facts, _ = _facts(medications=[{**METFORMIN, "status": "unknown"}])

    assert facts.medications.status == UNKNOWN


def test_record_items_become_citable_sources() -> None:
    facts, _ = _facts(medications=[METFORMIN])

    assert record_source_texts(facts) == {
        "record.medications.0": "Metformin 500 mg oral twice daily"
    }


def test_patient_mismatch_blocks() -> None:
    facts, findings = build_clinical_facts(record(patient_id=uuid4()), expected_patient_id=PATIENT_ID)

    assert facts is None
    assert [(f.code, f.severity) for f in findings] == [
        (FindingCode.PATIENT_RECORD_MISMATCH, Severity.BLOCK)
    ]


def test_malformed_record_blocks() -> None:
    for broken in ({}, {"patient": {"id": str(PATIENT_ID)}}, {**record(), "allergies": None}):
        facts, findings = build_clinical_facts(broken, expected_patient_id=PATIENT_ID)
        assert facts is None
        assert findings[0].code == FindingCode.CONTEXT_RECORD_MALFORMED
