"""Checks for medication changes, reported separately from the note.

Deterministic and lexical, like the note checks. For every change:
1. Evidence: each citation must exist verbatim (reuses ``verify_evidence``).
2. Record link: change / discontinue / existing must name a medication in the record.
3. Action wording: the quote must show the clinician starting, changing, or stopping it,
   so a medication that was only mentioned is never treated as a new prescription.
4. Details: every stated strength, dose, route, frequency, and duration must appear in
   the quotes (or, for a recorded medication, the record). Missing details are never
   filled in; a prescription without a dose or strength and a frequency cannot be saved.
5. Allergies: a new or changed medication is compared with the recorded allergies, by
   name and by a small, fixed drug-class table. A possible conflict needs the
   clinician's explicit acknowledgement. Allergies are never changed here.
6. Interactions: NOT checked. No verified interaction source exists in this project, so
   every new or changed medication gets an INFO finding saying so. A verified service
   can be added in ``check_interactions`` later.

Severities follow the note checks: unsupported AI content blocks, unsupported clinician
content needs review. A BLOCK here prevents approval of the medication changes (the
doctor edits or removes the item); it does not end the note workflow.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from app.guardrails import evidence as ev
from app.guardrails.output_checks import _missing_evidence, _strict, verify_evidence
from app.guardrails.result import Finding, FindingCode, Severity, finding
from app.schemas.clinical_context import ClinicalFacts, ClinicalItem, InformationStatus
from app.schemas.clinical_note import MedicationChange, PERSISTED_MEDICATION_ACTIONS

DETAIL_FIELDS = ("strength", "dose", "route", "frequency", "duration")

# Words that show what the clinician did with a medication. Checked in the cited quote.
ACTION_CUES: dict[str, tuple[str, ...]] = {
    "new": ("start", "started", "starting", "prescribe", "prescribed", "prescribing",
            "commence", "commenced", "begin", "give", "add", "trial of", "course of"),
    "change": ("increase", "increased", "decrease", "decreased", "reduce", "reduced",
               "change", "changed", "switch", "adjust", "titrate", "up to", "down to"),
    "discontinue": ("stop", "stopped", "stopping", "discontinue", "discontinued", "cease",
                    "ceased", "withdraw", "come off", "no longer take"),
}

# A deliberately small, fixed table used ONLY to flag possible allergy cross-reactivity
# for clinician review. It is not a complete drug classification and a missing match
# never means a medication is safe.
DRUG_CLASSES: dict[str, frozenset[str]] = {
    "penicillins": frozenset({
        "penicillin", "penicillins", "amoxicillin", "ampicillin", "flucloxacillin",
        "phenoxymethylpenicillin", "benzylpenicillin", "piperacillin", "co-amoxiclav",
        "pivmecillinam", "temocillin",
    }),
    "nsaids": frozenset({
        "nsaid", "nsaids", "ibuprofen", "naproxen", "diclofenac", "aspirin", "celecoxib",
        "etoricoxib", "mefenamic acid", "indometacin", "ketoprofen",
    }),
    "opioids": frozenset({
        "opioid", "opioids", "codeine", "co-codamol", "dihydrocodeine", "morphine",
        "tramadol", "oxycodone",
    }),
}


def _has_cue(action: str, text: str) -> bool:
    return any(ev.contains_phrase(cue, text) for cue in ACTION_CUES.get(action, ()))


def allergy_match(medication: str, substance: str) -> tuple[str, str | None] | None:
    """('same_substance', None) or ('same_class', class name) or None."""
    if ev.contains_phrase(substance, medication) or ev.contains_phrase(medication, substance):
        return "same_substance", None
    for drug_class, members in DRUG_CLASSES.items():
        if (any(ev.contains_phrase(m, substance) for m in members)
                and any(ev.contains_phrase(m, medication) for m in members)):
            return "same_class", drug_class
    return None


def _record_item(change: MedicationChange, facts: ClinicalFacts) -> ClinicalItem | None:
    return next((i for i in facts.medications.items if i.source_id == change.record_source_id), None)


def _same_name(a: str, b: str) -> bool:
    return ev.contains_phrase(a, b) or ev.contains_phrase(b, a)


def _check_change(index: int, change: MedicationChange, facts: ClinicalFacts,
                  sources: Mapping[str, str]) -> list[Finding]:
    path = f"medication_changes[{index}]"
    severity = _strict(change.provenance)
    quotes, findings = verify_evidence(change.evidence, sources, path)
    joined = " ".join(quotes)
    record = _record_item(change, facts)

    # Record link.
    if change.action == "new":
        if any(_same_name(item.label, change.name) and item.status == InformationStatus.CONFIRMED_PRESENT
               for item in facts.medications.items):
            findings.append(finding(FindingCode.MEDICATION_ALREADY_CURRENT, Severity.NEEDS_REVIEW,
                                    f"{path}.name"))
    elif record is None or not _same_name(record.label, change.name):
        findings.append(finding(FindingCode.MEDICATION_NOT_IN_RECORD, Severity.BLOCK,
                                f"{path}.record_source_id"))

    # Evidence and action wording.
    if not change.evidence:
        if not (change.action == "existing" and record is not None):
            findings.append(_missing_evidence(change.provenance, path))
    elif quotes:
        if change.action != "existing" and not _has_cue(change.action, joined):
            findings.append(finding(FindingCode.MEDICATION_ACTION_NOT_SUPPORTED, severity,
                                    f"{path}.action"))
        if not ev.contains_phrase(change.name, joined) and record is None:
            findings.append(finding(FindingCode.MEDICATION_NOT_IN_SOURCES, severity, f"{path}.name"))

    # Stated details must come from the quotes (or the record for a recorded medication).
    for field in DETAIL_FIELDS:
        value = getattr(change, field)
        if value is None:
            continue
        recorded = record.attributes.get(field) if record is not None else None
        in_record = recorded is not None and ev.normalize(recorded) == ev.normalize(value)
        if not ev.contains_phrase(value, joined) and not in_record:
            findings.append(finding(FindingCode.MEDICATION_ATTRIBUTE_UNSUPPORTED, severity,
                                    f"{path}.{field}"))
    if change.start_date or change.end_date:
        findings.append(finding(FindingCode.MEDICATION_DATE_UNVERIFIED, Severity.NEEDS_REVIEW,
                                f"{path}.dates"))

    # Required details for anything that will be saved as current.
    if change.action in ("new", "change"):
        if change.dose is None and change.strength is None:
            findings.append(finding(FindingCode.MEDICATION_DETAILS_INCOMPLETE, Severity.BLOCK,
                                    f"{path}.dose"))
        if change.frequency is None:
            findings.append(finding(FindingCode.MEDICATION_DETAILS_INCOMPLETE, Severity.BLOCK,
                                    f"{path}.frequency"))
        if change.route is None:
            findings.append(finding(FindingCode.MEDICATION_ROUTE_NOT_STATED, Severity.NEEDS_REVIEW,
                                    f"{path}.route"))
        if change.duration is None:
            findings.append(finding(FindingCode.MEDICATION_DURATION_NOT_STATED, Severity.INFO,
                                    f"{path}.duration"))
    return findings


def check_allergies(changes: Sequence[MedicationChange],
                    facts: ClinicalFacts) -> tuple[list[Finding], list[dict[str, Any]]]:
    """Possible allergy conflicts for new and changed medications.

    Returns findings (codes only) and, for display to the clinician, each conflict with
    the recorded substance and reaction exactly as recorded.
    """
    findings: list[Finding] = []
    conflicts: list[dict[str, Any]] = []
    for index, change in enumerate(changes):
        if change.action not in ("new", "change"):
            continue
        path = f"medication_changes[{index}]"
        for item in facts.allergies.items:
            match = allergy_match(change.name, item.label)
            if match is None:
                continue
            kind, drug_class = match
            findings.append(finding(FindingCode.MEDICATION_ALLERGY_CONFLICT, Severity.NEEDS_REVIEW,
                                    f"{path}.allergy.{item.source_id}"))
            conflicts.append({
                "change_index": index, "medication": change.name,
                "allergy_substance": item.label,
                "reaction": item.attributes.get("reaction"),
                "severity": item.attributes.get("severity"),
                "match": kind, "drug_class": drug_class,
            })
        if facts.allergies.status == InformationStatus.UNKNOWN:
            # Empty, "not documented", or conflicting allergy records.
            findings.append(finding(FindingCode.MEDICATION_ALLERGY_STATUS_UNKNOWN,
                                    Severity.NEEDS_REVIEW, f"{path}.allergies"))
    return findings, conflicts


def check_interactions(changes: Sequence[MedicationChange], facts: ClinicalFacts) -> list[Finding]:
    """Boundary for a verified drug-interaction service. None is configured, so this
    never claims a check happened: it reports that interactions were not checked."""
    if any(c.action in ("new", "change") for c in changes):
        return [finding(FindingCode.MEDICATION_INTERACTIONS_NOT_CHECKED, Severity.INFO,
                        "medication_changes")]
    return []


def check_medication_changes(
    changes: Sequence[MedicationChange], facts: ClinicalFacts, sources: Mapping[str, str]
) -> tuple[list[Finding], list[dict[str, Any]]]:
    findings: list[Finding] = []
    for index, change in enumerate(changes):
        findings += _check_change(index, change, facts, sources)
    allergy_findings, conflicts = check_allergies(changes, facts)
    return findings + allergy_findings + check_interactions(changes, facts), conflicts


def persisted_changes(changes: Sequence[MedicationChange]) -> list[MedicationChange]:
    """The changes that are written to the medication record (not 'existing')."""
    return [c for c in changes if c.action in PERSISTED_MEDICATION_ACTIONS]
