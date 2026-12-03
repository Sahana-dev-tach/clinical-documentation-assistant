"""Clinical context guardrails: identity match and three-state normalisation.

Mapping rules (an empty result is never CONFIRMED_ABSENT):
- Allergies: known_allergy rows -> PRESENT; a no_known_allergies row alone -> ABSENT;
  no rows, unknown, not_documented, or a conflict -> UNKNOWN.
- Medications: current rows -> PRESENT; unknown-status rows -> UNKNOWN items;
  otherwise UNKNOWN. The database cannot confirm absence of medications.
- Conditions: active/resolved rows -> PRESENT; unknown rows -> UNKNOWN items;
  otherwise UNKNOWN.
"""

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from app.guardrails.result import Finding, FindingCode, Severity, finding
from app.schemas.clinical_context import (
    RECORD_SOURCE_PREFIX,
    ClinicalCategory,
    ClinicalFacts,
    ClinicalItem,
    InformationStatus,
)

PRESENT = InformationStatus.CONFIRMED_PRESENT
ABSENT = InformationStatus.CONFIRMED_ABSENT
UNKNOWN = InformationStatus.UNKNOWN


class ContextError(ValueError):
    """The record cannot be interpreted safely; callers must block."""


def _items(record: Mapping[str, Any], key: str) -> list[Mapping[str, Any]]:
    section = record.get(key)
    if not isinstance(section, Mapping) or not isinstance(section.get("items"), list):
        raise ContextError(f"record section {key} is malformed")
    items = section["items"]
    if not all(isinstance(item, Mapping) for item in items):
        raise ContextError(f"record section {key} has malformed items")
    return items


def _item(
    category: str, index: int, label: Any, status: InformationStatus, record_status: Any,
    **attributes: Any,
) -> ClinicalItem:
    if not isinstance(label, str) or not label.strip() or not isinstance(record_status, str):
        raise ContextError(f"record item in {category} is malformed")
    return ClinicalItem(
        label=label.strip(),
        status=status,
        record_status=record_status,
        attributes={k: (v if isinstance(v, str) else None) for k, v in attributes.items()},
        source_id=f"{RECORD_SOURCE_PREFIX}{category}.{index}",
    )


def _allergies(rows: list[Mapping[str, Any]]) -> tuple[ClinicalCategory, list[Finding]]:
    known = [r for r in rows if r.get("status") == "known_allergy"]
    has_nka = any(r.get("status") == "no_known_allergies" for r in rows)
    items = tuple(
        _item("allergies", i, r.get("substance"), PRESENT, r.get("status"),
              reaction=r.get("reaction"), severity=r.get("severity"))
        for i, r in enumerate(known)
    )
    if known and has_nka:
        conflict = finding(
            FindingCode.ALLERGY_STATUS_CONFLICT, Severity.NEEDS_REVIEW, "context.allergies"
        )
        return ClinicalCategory(status=UNKNOWN, items=items), [conflict]
    if known:
        return ClinicalCategory(status=PRESENT, items=items), []
    if has_nka:
        return ClinicalCategory(status=ABSENT), []
    return ClinicalCategory(status=UNKNOWN), []


def _medications(rows: list[Mapping[str, Any]]) -> ClinicalCategory:
    items = []
    for index, row in enumerate(rows):
        status = {"current": PRESENT, "unknown": UNKNOWN}.get(row.get("status"))
        if status is None:
            continue  # historical medications are not current context
        items.append(
            _item("medications", index, row.get("name"), status, row.get("status"),
                  strength=row.get("strength"), dose=row.get("dose"), route=row.get("route"),
                  frequency=row.get("frequency"), duration=row.get("duration"))
        )
    category_status = PRESENT if any(i.status == PRESENT for i in items) else UNKNOWN
    return ClinicalCategory(status=category_status, items=tuple(items))


def _conditions(rows: list[Mapping[str, Any]]) -> ClinicalCategory:
    items = []
    for index, row in enumerate(rows):
        status = PRESENT if row.get("status") in {"active", "resolved"} else UNKNOWN
        items.append(_item("conditions", index, row.get("name"), status, row.get("status")))
    category_status = PRESENT if any(i.status == PRESENT for i in items) else UNKNOWN
    return ClinicalCategory(status=category_status, items=tuple(items))


def build_clinical_facts(
    record: Mapping[str, Any], *, expected_patient_id: UUID
) -> tuple[ClinicalFacts | None, list[Finding]]:
    """Return facts plus findings; a mismatch or malformed record blocks."""
    try:
        patient = record.get("patient") if isinstance(record, Mapping) else None
        if not isinstance(patient, Mapping) or not isinstance(patient.get("id"), str):
            raise ContextError("record patient is malformed")
        if UUID(patient["id"]) != expected_patient_id:
            return None, [
                finding(FindingCode.PATIENT_RECORD_MISMATCH, Severity.BLOCK, "context.patient")
            ]
        allergies, findings = _allergies(_items(record, "allergies"))
        facts = ClinicalFacts(
            patient_id=expected_patient_id,
            allergies=allergies,
            medications=_medications(_items(record, "current_medications")),
            conditions=_conditions(_items(record, "medical_conditions")),
        )
        return facts, findings
    except (ContextError, ValueError, TypeError):
        return None, [
            finding(FindingCode.CONTEXT_RECORD_MALFORMED, Severity.BLOCK, "context.record")
        ]


def record_source_texts(facts: ClinicalFacts) -> dict[str, str]:
    """Expose record items as citable sources (IDs like ``record.medications.0``)."""
    sources: dict[str, str] = {}
    for category in (facts.allergies, facts.medications, facts.conditions):
        for item in category.items:
            values = [item.label, *(v for v in item.attributes.values() if v)]
            sources[item.source_id] = " ".join(values)
    return sources
