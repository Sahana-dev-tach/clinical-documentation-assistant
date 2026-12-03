"""Milestone 7: short clinical free-text fields must be redacted before tracing."""

import pytest

from app.core.trace_redaction import REDACTED_CLINICAL, redact_trace_payload

SHORT_SYNTHETIC_TEXT = "SYNTHETIC short clinical text"


@pytest.mark.parametrize(
    "key",
    [
        "clinical_reason",
        "reason",
        "description",
        "presenting_complaint",
        "assessment",
        "examination_findings",
        "patient_response",
        "comments",
        "evidence",
        "quote",
        "statement",
        "source_segments",
        "term",
        "dose",
        "route",
        "frequency",
        "duration",
        "substance",
        "reaction",
        "severity",
        "reference_code",
        "drug_name",
    ],
)
def test_short_clinical_values_under_clinical_keys_are_redacted(key: str) -> None:
    redacted = redact_trace_payload({key: SHORT_SYNTHETIC_TEXT})

    assert redacted[key] == REDACTED_CLINICAL
    assert SHORT_SYNTHETIC_TEXT not in str(redacted)


def test_safe_operational_keys_are_kept() -> None:
    payload = {
        "tool_name": "get_patient_record",
        "argument_keys": ["patient_id", "consultation_id"],
        "result_keys": ["allergies"],
        "guardrail_decision": "needs_review",
        "guardrail_codes": ["EVIDENCE_QUOTE_NOT_FOUND"],
        "guardrail_issue_count": 1,
    }

    assert redact_trace_payload(payload) == payload
