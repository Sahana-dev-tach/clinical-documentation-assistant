"""Deterministic MOCK draft generator (no LLM), used by tests in place of OpenAI.

It only copies from its inputs, so it cannot invent anything:
- each consultation sentence becomes a statement that quotes itself;
- a sentence that states absence ("denies any allergies") becomes a structured
  AbsenceStatement citing that sentence;
- record medications, allergies, and conditions are cited from the record;
- unknown allergy status is left ``not_documented`` and never becomes "no known
  allergies".

The OpenAI generator (app/services/note_generator.py) has the same inputs and output:
(segments, facts) -> NoteDraft, and its output goes through the same guardrails.
"""

import re
from collections.abc import Sequence
from typing import Any

from app.guardrails.evidence import states_absence
from app.schemas.clinical_context import ClinicalFacts, InformationStatus, SourceSegment
from app.schemas.clinical_note import ABSENCE_SECTION, NOTE_SECTIONS, NoteDraft

PRESENT = InformationStatus.CONFIRMED_PRESENT
ABSENT = InformationStatus.CONFIRMED_ABSENT
MAX_CHUNK = 500
ABSENCE_CATEGORIES = ("allergies", "medications", "conditions")


def _sentences(text: str) -> list[str]:
    """Split into sentences, then into <=500-character chunks at word boundaries."""
    chunks: list[str] = []
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        sentence = sentence.strip().rstrip(".!?").strip()
        while len(sentence) > MAX_CHUNK:
            space = sentence.rfind(" ", 0, MAX_CHUNK)
            cut = space if space > 0 else MAX_CHUNK
            chunks.append(sentence[:cut].strip())
            sentence = sentence[cut:].strip()
        if sentence:
            chunks.append(sentence)
    return chunks


def _cite(source_id: str, quote: str) -> list[dict[str, str]]:
    return [{"source_id": source_id, "quote": quote}]


def _text(value: str, source_id: str) -> dict[str, Any]:
    return {"kind": "text", "provenance": "ai_generated", "text": value,
            "evidence": _cite(source_id, value)}


def _section(statements: list[dict[str, Any]], status: str = "documented") -> dict[str, Any]:
    return {"status": status, "statements": statements} if statements else {"status": "not_documented"}


def _record_text(item: Any) -> str:
    return " ".join([item.label, *(v for v in item.attributes.values() if v)])


def generate_draft(segments: Sequence[SourceSegment], facts: ClinicalFacts) -> NoteDraft:
    history: list[dict[str, Any]] = []
    absences: dict[str, dict[str, Any]] = {}
    for segment in segments:
        for sentence in _sentences(segment.text):
            category = next((c for c in ABSENCE_CATEGORIES if states_absence(c, sentence)), None)
            if category is not None:
                absences.setdefault(category, {
                    "kind": "absence", "category": category, "provenance": "ai_generated",
                    "evidence": _cite(segment.id, sentence),
                })
            else:
                history.append(_text(sentence, segment.id))

    medications = [
        {"kind": "medication", "provenance": "ai_generated", "name": item.label,
         **{k: item.attributes.get(k) for k in ("dose", "route", "frequency")},
         "evidence": _cite(item.source_id, item.label)}
        for item in facts.medications.items
    ]
    allergies = [_text(_record_text(item), item.source_id) for item in facts.allergies.items]
    if facts.allergies.status == ABSENT:
        # Recorded "no known allergies": the record itself is the evidence.
        allergies = [{"kind": "absence", "category": "allergies", "provenance": "ai_generated"}]
    conditions = [_text(_record_text(item), item.source_id) for item in facts.conditions.items]

    sections: dict[str, Any] = {name: {"status": "not_documented"} for name in NOTE_SECTIONS}
    sections["history_of_presenting_complaint"] = _section(history)
    sections["current_medications"] = _section(medications)
    sections["allergies"] = _section(allergies)
    sections["relevant_medical_history"] = _section(
        conditions, "uncertain" if facts.conditions.unknown_items else "documented"
    )
    # Consultation absence is always kept, even if it contradicts the record, so the
    # guardrails can see (and block) the conflict rather than it being hidden here.
    for category, statement in absences.items():
        name = ABSENCE_SECTION[category]
        existing = sections[name].get("statements", [])
        if any(s.get("kind") == "absence" for s in existing):
            continue  # recorded NKA already states it
        sections[name] = _section([*existing, statement], sections[name].get("status", "documented")
                                  if existing else "documented")
    return NoteDraft.model_validate(sections)
