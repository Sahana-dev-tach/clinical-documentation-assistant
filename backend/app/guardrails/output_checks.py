"""Output guardrails: every statement is checked against the content of its evidence.

A cited source ID is never accepted as proof by itself: the quote must appear verbatim
in that source, and the statement's terms, numbers, side, certainty, and polarity must
be supported by the quote. AI-generated content that fails is blocked; content the
clinician wrote is flagged for review, except where a safety invariant always blocks.
"""

import re
from collections.abc import Mapping, Sequence

from app.guardrails import evidence as ev
from app.guardrails.result import Finding, FindingCode, Severity, finding
from app.schemas.clinical_context import ClinicalFacts, ClinicalItem, InformationStatus
from app.schemas.clinical_note import (
    AbsenceStatement,
    DiagnosisStatement,
    Evidence,
    FindingStatement,
    FollowUpDraft,
    MedicationStatement,
    NoteDraft,
    Provenance,
    SectionStatus,
    Statement,
    TextStatement,
)

PRESENT = InformationStatus.CONFIRMED_PRESENT
ABSENT = InformationStatus.CONFIRMED_ABSENT

# Booked/confirmed wording is never allowed: a follow-up request is not an appointment.
_BOOKED = re.compile(
    r"\b(booked|confirmed appointment|appointment (?:is |has been )?"
    r"(?:confirmed|booked|scheduled|arranged)|(?:has been|is|was) scheduled|"
    r"scheduled (?:for|on)|appointment (?:on|at) )",
    re.IGNORECASE,
)
# Absence must use AbsenceStatement so it can be checked against the record.
_FREE_TEXT_ABSENCE = re.compile(
    r"\b(nkda|nka|no known (?:drug )?allerg\w*|no allerg\w*|denies (?:any )?allerg\w*|"
    r"no (?:regular |current )?medic\w*|not on any medic\w*|no (?:significant |relevant )?"
    r"(?:past )?medical history|no pmh|nil (?:known|regular)\b)",
    re.IGNORECASE,
)


def _strict(provenance: Provenance) -> Severity:
    """Unsupported AI content blocks; unsupported clinician content needs review."""
    return Severity.BLOCK if provenance == Provenance.AI_GENERATED else Severity.NEEDS_REVIEW


def verify_evidence(
    items: Sequence[Evidence], sources: Mapping[str, str], path: str
) -> tuple[list[str], list[Finding]]:
    quotes: list[str] = []
    findings: list[Finding] = []
    for index, item in enumerate(items):
        source = sources.get(item.source_id)
        if source is None:
            findings.append(finding(FindingCode.EVIDENCE_SOURCE_NOT_FOUND, Severity.BLOCK,
                                    f"{path}.evidence[{index}]"))
        elif not ev.contains_phrase(item.quote, source):
            findings.append(finding(FindingCode.EVIDENCE_QUOTE_NOT_FOUND, Severity.BLOCK,
                                    f"{path}.evidence[{index}]"))
        else:
            quotes.append(item.quote)
    return quotes, findings


def _support(
    text: str, quotes: list[str], provenance: Provenance, path: str, *, hedged_ok: bool
) -> list[Finding]:
    """Terms, numbers, polarity, and certainty of ``text`` against verified quotes."""
    joined = " ".join(quotes)
    findings: list[Finding] = []
    supported, total = ev.term_support(text, joined)
    if total and supported == 0:
        findings.append(finding(FindingCode.TERM_NOT_SUPPORTED, _strict(provenance), path))
    elif total and supported / total < 0.5:
        findings.append(finding(FindingCode.TERM_NOT_SUPPORTED, _strict(provenance), path))
    elif supported < total:
        findings.append(finding(FindingCode.TERM_PARTIALLY_SUPPORTED, Severity.NEEDS_REVIEW, path))
    if not ev.numbers(text) <= ev.numbers(joined):
        findings.append(finding(FindingCode.NUMBER_NOT_SUPPORTED, _strict(provenance), path))
    if not ev.time_units(text) <= ev.time_units(joined):
        findings.append(finding(FindingCode.TIME_UNIT_NOT_SUPPORTED, _strict(provenance), path))
    if not ev.has_negation(text) and ev.negates_terms(text, joined):
        findings.append(finding(FindingCode.NEGATED_EVIDENCE, Severity.NEEDS_REVIEW, path))
    if ev.has_negation(text) and not ev.has_negation(joined):
        # The statement says something is absent, but its evidence does not.
        findings.append(finding(FindingCode.NEGATION_NOT_IN_EVIDENCE, _strict(provenance), path))
    if not hedged_ok and ev.has_hedge(joined) and not ev.has_hedge(text):
        findings.append(finding(FindingCode.UNCERTAINTY_UPGRADED, Severity.NEEDS_REVIEW, path))
    return findings


def _match_record_medication(name: str, facts: ClinicalFacts) -> ClinicalItem | None:
    wanted = ev.normalize(name)
    for item in facts.medications.items:
        label = ev.normalize(item.label)
        if label == wanted or ev.contains_phrase(item.label, name) or ev.contains_phrase(name, item.label):
            return item
    return None


def _check_medication(
    statement: MedicationStatement, quotes: list[str], facts: ClinicalFacts, path: str
) -> list[Finding]:
    findings: list[Finding] = []
    joined = " ".join(quotes)
    record = _match_record_medication(statement.name, facts)
    severity = _strict(statement.provenance)
    if record is None and not ev.contains_phrase(statement.name, joined):
        if statement.evidence or statement.provenance == Provenance.AI_GENERATED:
            findings.append(finding(FindingCode.MEDICATION_NOT_IN_SOURCES, severity, f"{path}.name"))
    if record is not None and record.status != PRESENT:
        findings.append(finding(FindingCode.MEDICATION_RECORD_STATUS_UNKNOWN,
                                Severity.NEEDS_REVIEW, f"{path}.name"))
    if joined and ev.negates_terms(statement.name, joined):
        findings.append(finding(FindingCode.NEGATED_EVIDENCE, Severity.NEEDS_REVIEW, f"{path}.name"))

    for attribute in ("dose", "route", "frequency", "duration"):
        value = getattr(statement, attribute)
        if value is None:
            continue
        attr_path = f"{path}.{attribute}"
        in_quotes = ev.contains_phrase(value, joined)
        recorded = record.attributes.get(attribute) if record is not None else None
        if recorded is not None and ev.normalize(recorded) != ev.normalize(value):
            code = (FindingCode.MEDICATION_CHANGED_FROM_RECORD if in_quotes
                    else FindingCode.MEDICATION_ATTRIBUTE_CONFLICT)
            findings.append(finding(code, Severity.NEEDS_REVIEW if in_quotes else severity, attr_path))
        elif recorded is None and not in_quotes:
            findings.append(finding(FindingCode.MEDICATION_ATTRIBUTE_UNSUPPORTED, severity, attr_path))
    return findings


def _check_absence(
    statement: AbsenceStatement, quotes: list[str], facts: ClinicalFacts, path: str
) -> list[Finding]:
    category = getattr(facts, statement.category)
    consultation_says_absent = any(ev.states_absence(statement.category, q) for q in quotes)
    if category.status == PRESENT:
        return [finding(FindingCode.ABSENCE_CONFLICTS_WITH_RECORD, Severity.BLOCK, path)]
    if statement.category == "allergies":
        if category.status == ABSENT:
            return []
        if consultation_says_absent:
            return [finding(FindingCode.ALLERGY_ABSENCE_FROM_CONSULTATION_ONLY,
                            Severity.NEEDS_REVIEW, path)]
        return [finding(FindingCode.ALLERGY_ABSENCE_WITH_UNKNOWN_STATUS, Severity.BLOCK, path)]
    if not consultation_says_absent:
        return [finding(FindingCode.ABSENCE_WITHOUT_EVIDENCE, Severity.BLOCK, path)]
    if category.unknown_items:
        return [finding(FindingCode.ABSENCE_WITH_UNKNOWN_RECORD_ITEMS, Severity.NEEDS_REVIEW, path)]
    return []


def _check_statement(
    statement: Statement, facts: ClinicalFacts, sources: Mapping[str, str], path: str
) -> list[Finding]:
    quotes, findings = verify_evidence(statement.evidence, sources, path)
    if isinstance(statement, AbsenceStatement):
        return findings + _check_absence(statement, quotes, facts, path)

    text = getattr(statement, "text", None)
    if text is not None:
        if _BOOKED.search(text):
            findings.append(finding(FindingCode.FOLLOW_UP_REPRESENTED_AS_BOOKED, Severity.BLOCK, path))
        if _FREE_TEXT_ABSENCE.search(text):
            findings.append(finding(FindingCode.ABSENCE_MUST_BE_STRUCTURED, Severity.BLOCK, path))

    if isinstance(statement, MedicationStatement):
        has_record = _match_record_medication(statement.name, facts) is not None
        if not statement.evidence and not has_record:
            findings.append(_missing_evidence(statement.provenance, path))
        return findings + _check_medication(statement, quotes, facts, path)

    if not statement.evidence:
        findings.append(_missing_evidence(statement.provenance, path))
        return findings
    if not quotes:
        return findings  # every citation already failed and blocks

    if isinstance(statement, DiagnosisStatement):
        findings += _support(statement.term, quotes, statement.provenance, path,
                             hedged_ok=statement.certainty != "confirmed")
    elif isinstance(statement, FindingStatement):
        findings += _support(statement.text, quotes, statement.provenance, path, hedged_ok=False)
        stated = ev.laterality(statement.text) | ({statement.laterality} if statement.laterality else set())
        if not stated <= ev.laterality(" ".join(quotes)):
            findings.append(finding(FindingCode.LATERALITY_MISMATCH, Severity.BLOCK, path))
    elif isinstance(statement, TextStatement):
        findings += _support(statement.text, quotes, statement.provenance, path, hedged_ok=False)
    return findings


def _missing_evidence(provenance: Provenance, path: str) -> Finding:
    if provenance == Provenance.AI_GENERATED:
        return finding(FindingCode.EVIDENCE_MISSING, Severity.BLOCK, path)
    return finding(FindingCode.CLINICIAN_STATEMENT_UNSOURCED, Severity.INFO, path)


def check_note(
    draft: NoteDraft, facts: ClinicalFacts, sources: Mapping[str, str]
) -> list[Finding]:
    findings: list[Finding] = []
    for name, section in draft.sections():
        if section.status == SectionStatus.UNCERTAIN:
            findings.append(finding(FindingCode.SECTION_MARKED_UNCERTAIN, Severity.INFO, name))
        for index, statement in enumerate(section.statements):
            findings += _check_statement(statement, facts, sources, f"{name}.statements[{index}]")
    if (
        facts.allergies.status == PRESENT
        and draft.allergies.status == SectionStatus.NOT_DOCUMENTED
    ):
        findings.append(finding(FindingCode.KNOWN_ALLERGIES_NOT_DOCUMENTED,
                                Severity.NEEDS_REVIEW, "allergies"))
    return findings


def check_follow_up(draft: FollowUpDraft, sources: Mapping[str, str]) -> list[Finding]:
    findings: list[Finding] = []
    if draft.patient_response != "accepted":
        findings.append(finding(FindingCode.FOLLOW_UP_NOT_ACCEPTED, Severity.BLOCK,
                                "follow_up.patient_response"))
    for field in ("follow_up_type", "clinical_reason"):
        if _BOOKED.search(getattr(draft, field)):
            findings.append(finding(FindingCode.FOLLOW_UP_REPRESENTED_AS_BOOKED,
                                    Severity.BLOCK, f"follow_up.{field}"))
    quotes, evidence_findings = verify_evidence(draft.evidence, sources, "follow_up")
    findings += evidence_findings
    if not draft.evidence:
        findings.append(_missing_evidence(draft.provenance, "follow_up"))
        return findings
    if not quotes:
        return findings
    findings += _support(draft.clinical_reason, quotes, draft.provenance,
                         "follow_up.clinical_reason", hedged_ok=False)
    joined = " ".join(quotes)
    unit = draft.requested_interval_unit.rstrip("s")
    if str(draft.requested_interval_value) not in ev.numbers(joined) or not any(
        token.startswith(unit) for token in ev.tokens(joined)
    ):
        findings.append(finding(FindingCode.NUMBER_NOT_SUPPORTED, _strict(draft.provenance),
                                "follow_up.requested_interval"))
    return findings
