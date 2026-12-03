"""Guardrail findings and reports.

Findings carry only a fixed code, a severity, and a field path. They never contain
clinical text, so reports are safe to return, log, audit, and trace.
"""

import hashlib
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, computed_field


class Severity(StrEnum):
    INFO = "info"
    NEEDS_REVIEW = "needs_review"
    BLOCK = "block"


class Decision(StrEnum):
    PASS = "pass"
    NEEDS_REVIEW = "needs_review"
    BLOCK = "block"


class FindingCode(StrEnum):
    # Input
    SOURCE_SEGMENTS_MISSING = "SOURCE_SEGMENTS_MISSING"
    SOURCE_SEGMENT_DUPLICATE_ID = "SOURCE_SEGMENT_DUPLICATE_ID"
    SOURCE_TEXT_TOO_LONG = "SOURCE_TEXT_TOO_LONG"
    SOURCE_CONTROL_CHARACTERS = "SOURCE_CONTROL_CHARACTERS"
    POSSIBLE_PROMPT_INJECTION = "POSSIBLE_PROMPT_INJECTION"
    # Clinical context
    PATIENT_RECORD_MISMATCH = "PATIENT_RECORD_MISMATCH"
    CONTEXT_RECORD_MALFORMED = "CONTEXT_RECORD_MALFORMED"
    ALLERGY_STATUS_CONFLICT = "ALLERGY_STATUS_CONFLICT"
    # Evidence and output
    EVIDENCE_MISSING = "EVIDENCE_MISSING"
    EVIDENCE_SOURCE_NOT_FOUND = "EVIDENCE_SOURCE_NOT_FOUND"
    EVIDENCE_QUOTE_NOT_FOUND = "EVIDENCE_QUOTE_NOT_FOUND"
    TERM_NOT_SUPPORTED = "TERM_NOT_SUPPORTED"
    TERM_PARTIALLY_SUPPORTED = "TERM_PARTIALLY_SUPPORTED"
    NUMBER_NOT_SUPPORTED = "NUMBER_NOT_SUPPORTED"
    TIME_UNIT_NOT_SUPPORTED = "TIME_UNIT_NOT_SUPPORTED"
    LATERALITY_MISMATCH = "LATERALITY_MISMATCH"
    UNCERTAINTY_UPGRADED = "UNCERTAINTY_UPGRADED"
    NEGATED_EVIDENCE = "NEGATED_EVIDENCE"
    NEGATION_NOT_IN_EVIDENCE = "NEGATION_NOT_IN_EVIDENCE"
    MEDICATION_NOT_IN_SOURCES = "MEDICATION_NOT_IN_SOURCES"
    MEDICATION_ATTRIBUTE_UNSUPPORTED = "MEDICATION_ATTRIBUTE_UNSUPPORTED"
    MEDICATION_ATTRIBUTE_CONFLICT = "MEDICATION_ATTRIBUTE_CONFLICT"
    MEDICATION_CHANGED_FROM_RECORD = "MEDICATION_CHANGED_FROM_RECORD"
    MEDICATION_RECORD_STATUS_UNKNOWN = "MEDICATION_RECORD_STATUS_UNKNOWN"
    ABSENCE_MUST_BE_STRUCTURED = "ABSENCE_MUST_BE_STRUCTURED"
    ABSENCE_WITHOUT_EVIDENCE = "ABSENCE_WITHOUT_EVIDENCE"
    ABSENCE_CONFLICTS_WITH_RECORD = "ABSENCE_CONFLICTS_WITH_RECORD"
    ABSENCE_WITH_UNKNOWN_RECORD_ITEMS = "ABSENCE_WITH_UNKNOWN_RECORD_ITEMS"
    ALLERGY_ABSENCE_FROM_CONSULTATION_ONLY = "ALLERGY_ABSENCE_FROM_CONSULTATION_ONLY"
    ALLERGY_ABSENCE_WITH_UNKNOWN_STATUS = "ALLERGY_ABSENCE_WITH_UNKNOWN_STATUS"
    KNOWN_ALLERGIES_NOT_DOCUMENTED = "KNOWN_ALLERGIES_NOT_DOCUMENTED"
    FOLLOW_UP_REPRESENTED_AS_BOOKED = "FOLLOW_UP_REPRESENTED_AS_BOOKED"
    FOLLOW_UP_NOT_ACCEPTED = "FOLLOW_UP_NOT_ACCEPTED"
    CLINICIAN_STATEMENT_UNSOURCED = "CLINICIAN_STATEMENT_UNSOURCED"
    SECTION_MARKED_UNCERTAIN = "SECTION_MARKED_UNCERTAIN"
    # Medication changes
    MEDICATION_ALLERGY_CONFLICT = "MEDICATION_ALLERGY_CONFLICT"
    MEDICATION_ALLERGY_STATUS_UNKNOWN = "MEDICATION_ALLERGY_STATUS_UNKNOWN"
    MEDICATION_NOT_IN_RECORD = "MEDICATION_NOT_IN_RECORD"
    MEDICATION_ALREADY_CURRENT = "MEDICATION_ALREADY_CURRENT"
    MEDICATION_ACTION_NOT_SUPPORTED = "MEDICATION_ACTION_NOT_SUPPORTED"
    MEDICATION_DETAILS_INCOMPLETE = "MEDICATION_DETAILS_INCOMPLETE"
    MEDICATION_ROUTE_NOT_STATED = "MEDICATION_ROUTE_NOT_STATED"
    MEDICATION_DURATION_NOT_STATED = "MEDICATION_DURATION_NOT_STATED"
    MEDICATION_DATE_UNVERIFIED = "MEDICATION_DATE_UNVERIFIED"
    MEDICATION_INTERACTIONS_NOT_CHECKED = "MEDICATION_INTERACTIONS_NOT_CHECKED"
    # Pipeline
    GUARDRAIL_CHECK_FAILED = "GUARDRAIL_CHECK_FAILED"


# Fixed, text-free explanations shown to the reviewing clinician.
FINDING_MESSAGES: dict[FindingCode, str] = {
    FindingCode.SOURCE_SEGMENTS_MISSING: "No consultation source text was supplied.",
    FindingCode.SOURCE_SEGMENT_DUPLICATE_ID: "Source segment identifiers must be unique.",
    FindingCode.SOURCE_TEXT_TOO_LONG: "Consultation source text exceeds the size limit.",
    FindingCode.SOURCE_CONTROL_CHARACTERS: "Source text contains unsupported control characters.",
    FindingCode.POSSIBLE_PROMPT_INJECTION: (
        "Text resembles instructions to an AI system; review before relying on it."
    ),
    FindingCode.PATIENT_RECORD_MISMATCH: "Retrieved record does not match the requested patient.",
    FindingCode.CONTEXT_RECORD_MALFORMED: "The patient record could not be interpreted safely.",
    FindingCode.ALLERGY_STATUS_CONFLICT: (
        "The record lists both known allergies and no known allergies; status is unknown."
    ),
    FindingCode.EVIDENCE_MISSING: "AI-generated statement has no supporting evidence.",
    FindingCode.EVIDENCE_SOURCE_NOT_FOUND: "Evidence cites a source that was not supplied.",
    FindingCode.EVIDENCE_QUOTE_NOT_FOUND: "Evidence quote does not appear in the cited source.",
    FindingCode.TERM_NOT_SUPPORTED: "Statement is not supported by its evidence.",
    FindingCode.TERM_PARTIALLY_SUPPORTED: (
        "Statement is only partly supported by its evidence; confirm wording."
    ),
    FindingCode.NUMBER_NOT_SUPPORTED: "A number in the statement does not appear in its evidence.",
    FindingCode.TIME_UNIT_NOT_SUPPORTED: (
        "A time unit (for example days or weeks) in the statement does not appear in its evidence."
    ),
    FindingCode.LATERALITY_MISMATCH: "Left/right side does not match the evidence.",
    FindingCode.UNCERTAINTY_UPGRADED: "Evidence is uncertain but the statement is definite.",
    FindingCode.NEGATED_EVIDENCE: "Evidence appears to negate the statement.",
    FindingCode.NEGATION_NOT_IN_EVIDENCE: (
        "Statement is negated (for example absent or denies) but its evidence is not."
    ),
    FindingCode.MEDICATION_NOT_IN_SOURCES: "Medication is not in the record or consultation.",
    FindingCode.MEDICATION_ATTRIBUTE_UNSUPPORTED: (
        "Medication dose, route, frequency, or duration is not in any source."
    ),
    FindingCode.MEDICATION_ATTRIBUTE_CONFLICT: (
        "Medication dose, route, or frequency conflicts with the record."
    ),
    FindingCode.MEDICATION_CHANGED_FROM_RECORD: (
        "Medication detail differs from the record but matches the consultation."
    ),
    FindingCode.MEDICATION_RECORD_STATUS_UNKNOWN: (
        "The record lists this medication with unknown status; confirm it is current."
    ),
    FindingCode.ABSENCE_MUST_BE_STRUCTURED: (
        "Statements of absence must use a structured absence statement."
    ),
    FindingCode.ABSENCE_WITHOUT_EVIDENCE: "Absence is stated without supporting evidence.",
    FindingCode.ABSENCE_CONFLICTS_WITH_RECORD: "Absence is stated but the record lists items.",
    FindingCode.ABSENCE_WITH_UNKNOWN_RECORD_ITEMS: (
        "Absence is stated but the record contains items of unknown status."
    ),
    FindingCode.ALLERGY_ABSENCE_FROM_CONSULTATION_ONLY: (
        "Recorded allergy status is unknown; absence relies on the consultation only."
    ),
    FindingCode.ALLERGY_ABSENCE_WITH_UNKNOWN_STATUS: (
        "Allergy status is unknown and cannot be stated as no known allergies."
    ),
    FindingCode.KNOWN_ALLERGIES_NOT_DOCUMENTED: (
        "The record lists known allergies but the allergy section is not documented."
    ),
    FindingCode.FOLLOW_UP_REPRESENTED_AS_BOOKED: (
        "A follow-up request must not be described as a booked or confirmed appointment."
    ),
    FindingCode.FOLLOW_UP_NOT_ACCEPTED: "A follow-up request requires explicit patient acceptance.",
    FindingCode.CLINICIAN_STATEMENT_UNSOURCED: "Clinician-authored statement has no cited source.",
    FindingCode.SECTION_MARKED_UNCERTAIN: "Section is marked uncertain.",
    FindingCode.MEDICATION_ALLERGY_CONFLICT: (
        "Possible conflict with a recorded allergy. Check the recorded substance and "
        "reaction before saving."
    ),
    FindingCode.MEDICATION_ALLERGY_STATUS_UNKNOWN: (
        "Allergy status is unknown, incomplete, or conflicting, so the allergy check "
        "could not be completed."
    ),
    FindingCode.MEDICATION_NOT_IN_RECORD: (
        "A changed, stopped, or confirmed medication must match a medication in the "
        "patient record."
    ),
    FindingCode.MEDICATION_ALREADY_CURRENT: "This new medication is already recorded as current.",
    FindingCode.MEDICATION_ACTION_NOT_SUPPORTED: (
        "The quote does not show the clinician starting, changing, or stopping this medication."
    ),
    FindingCode.MEDICATION_DETAILS_INCOMPLETE: (
        "A prescription or change needs a dose or strength and a frequency before it can be saved."
    ),
    FindingCode.MEDICATION_ROUTE_NOT_STATED: "The route is not stated; confirm it before saving.",
    FindingCode.MEDICATION_DURATION_NOT_STATED: "No duration is stated.",
    FindingCode.MEDICATION_DATE_UNVERIFIED: "Confirm the medication start or end date.",
    FindingCode.MEDICATION_INTERACTIONS_NOT_CHECKED: (
        "Drug interactions were not checked: no verified interaction source is configured."
    ),
    FindingCode.GUARDRAIL_CHECK_FAILED: "A safety check could not complete; content is blocked.",
}


class Finding(BaseModel):
    model_config = ConfigDict(frozen=True)

    code: FindingCode
    severity: Severity
    field_path: str

    @computed_field  # type: ignore[prop-decorator]
    @property
    def id(self) -> str:
        """Deterministic, so acknowledgements bind to this exact finding."""
        digest = hashlib.sha256(f"{self.code}|{self.field_path}".encode()).hexdigest()
        return digest[:16]

    @computed_field  # type: ignore[prop-decorator]
    @property
    def message(self) -> str:
        return FINDING_MESSAGES[self.code]


def finding(code: FindingCode, severity: Severity, field_path: str) -> Finding:
    return Finding(code=code, severity=severity, field_path=field_path)


class GuardrailReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    findings: tuple[Finding, ...] = ()

    @classmethod
    def from_findings(cls, findings: list[Finding]) -> "GuardrailReport":
        unique = {item.id: item for item in findings}
        return cls(findings=tuple(sorted(unique.values(), key=lambda f: f.field_path)))

    @computed_field  # type: ignore[prop-decorator]
    @property
    def decision(self) -> Decision:
        severities = {item.severity for item in self.findings}
        if Severity.BLOCK in severities:
            return Decision.BLOCK
        if Severity.NEEDS_REVIEW in severities:
            return Decision.NEEDS_REVIEW
        return Decision.PASS

    @property
    def review_finding_ids(self) -> frozenset[str]:
        return frozenset(
            item.id for item in self.findings if item.severity == Severity.NEEDS_REVIEW
        )

    def trace_summary(self) -> dict[str, object]:
        """Codes only; key names chosen to pass trace redaction unchanged."""
        return {
            "guardrail_decision": self.decision.value,
            "guardrail_codes": sorted({item.code.value for item in self.findings}),
            "guardrail_issue_count": len(self.findings),
        }
