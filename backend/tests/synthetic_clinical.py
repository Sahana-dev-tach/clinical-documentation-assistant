"""Fictional records, sources, and drafts for guardrail tests. No real patient data."""

from typing import Any
from uuid import UUID

from app.schemas.clinical_context import SourceSegment
from app.schemas.clinical_note import NOTE_SECTIONS, NoteDraft

PATIENT_ID = UUID("6a1f0c8e-2b7d-4f4e-9c55-000000000001")
CONSULTATION_ID = UUID("6a1f0c8e-2b7d-4f4e-9c55-000000000002")
CLINICIAN_ID = UUID("6a1f0c8e-2b7d-4f4e-9c55-000000000003")

SEGMENTS = (
    SourceSegment(id="s1", text="Patient reports a dry cough for three days. No fever."),
    SourceSegment(
        id="s2",
        text="Started amoxicillin 500 mg oral three times daily for 5 days.",
    ),
    SourceSegment(id="s3", text="Chest examination: crackles at the left base. Possible pneumonia."),
    SourceSegment(id="s4", text="Plan to review in 2 weeks if the cough persists."),
)


def record(
    *,
    allergies: list[dict[str, Any]] | None = None,
    medications: list[dict[str, Any]] | None = None,
    conditions: list[dict[str, Any]] | None = None,
    patient_id: UUID = PATIENT_ID,
) -> dict[str, Any]:
    """Shape returned by the MCP get_patient_record tool."""
    return {
        "patient": {
            "id": str(patient_id),
            "reference_code": "SYNTHETIC-GUARDRAIL-001",
            "given_name": "Fictional",
            "family_name": "Guardrail Patient",
            "date_of_birth": "1980-01-01",
        },
        "medical_conditions": {"information_status": "x", "items": conditions or []},
        "current_medications": {"information_status": "x", "items": medications or []},
        "allergies": {"information_status": "x", "items": allergies or []},
    }


METFORMIN = {
    "name": "Metformin",
    "dose": "500 mg",
    "route": "oral",
    "frequency": "twice daily",
    "status": "current",
    "started_on": None,
    "ended_on": None,
}


def evidence(source_id: str, quote: str) -> dict[str, str]:
    return {"source_id": source_id, "quote": quote}


def text(value: str, *quotes: dict[str, str], provenance: str = "ai_generated") -> dict:
    return {"kind": "text", "text": value, "provenance": provenance, "evidence": list(quotes)}


def documented(*statements: dict, status: str = "documented") -> dict:
    return {"status": status, "statements": list(statements)}


def draft(**sections: dict) -> NoteDraft:
    """All sections not documented unless overridden."""
    body = {name: {"status": "not_documented"} for name in NOTE_SECTIONS}
    body.update(sections)
    return NoteDraft.model_validate(body)


def supported_draft() -> NoteDraft:
    """A fully supported draft that should pass every check."""
    return draft(
        presenting_complaint=documented(
            text("Dry cough for three days", evidence("s1", "dry cough for three days"))
        ),
        current_medications=documented(
            {
                "kind": "medication",
                "provenance": "ai_generated",
                "name": "Amoxicillin",
                "dose": "500mg",
                "route": "oral",
                "frequency": "three times daily",
                "duration": "5 days",
                "evidence": [evidence("s2", "amoxicillin 500 mg oral three times daily for 5 days")],
            }
        ),
        examination_findings=documented(
            {
                "kind": "finding",
                "provenance": "ai_generated",
                "text": "Crackles at the left base",
                "laterality": "left",
                "evidence": [evidence("s3", "crackles at the left base")],
            }
        ),
        assessment=documented(
            {
                "kind": "diagnosis",
                "provenance": "ai_generated",
                "term": "Pneumonia",
                "certainty": "suspected",
                "evidence": [evidence("s3", "Possible pneumonia")],
            }
        ),
    )
