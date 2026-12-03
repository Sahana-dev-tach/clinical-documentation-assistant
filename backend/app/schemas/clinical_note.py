"""Structured note drafts made of evidence-cited statements.

The draft is validated by guardrails, then rendered into the existing nine-section
note content accepted by the MCP ``approve_clinical_note``/``save_clinical_note`` tools.
"""

from datetime import date
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

# Must equal mcp-server/services/clinical_notes.py NOTE_SECTIONS (contract-tested).
NOTE_SECTIONS = (
    "presenting_complaint",
    "history_of_presenting_complaint",
    "relevant_medical_history",
    "current_medications",
    "allergies",
    "examination_findings",
    "assessment",
    "management_plan",
    "follow_up_plan",
)
NOT_DOCUMENTED_TEXT = "Not documented in this consultation."
UNCERTAIN_PREFIX = "[Uncertain] "


def has_follow_up_plan(content: dict) -> bool:
    """True when a note's follow-up plan section says something (not "not documented").

    An uncertain plan still counts: the clinician should decide on it, not the app.
    """
    plan = content.get("follow_up_plan")
    return isinstance(plan, str) and plan.strip() not in ("", NOT_DOCUMENTED_TEXT)

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class SectionStatus(StrEnum):
    DOCUMENTED = "documented"
    UNCERTAIN = "uncertain"
    NOT_DOCUMENTED = "not_documented"


class Provenance(StrEnum):
    AI_GENERATED = "ai_generated"
    CLINICIAN_AUTHORED = "clinician_authored"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Evidence(_Strict):
    source_id: Annotated[str, StringConstraints(min_length=1, max_length=80)]
    quote: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class _Statement(_Strict):
    provenance: Provenance
    evidence: tuple[Evidence, ...] = Field(default=(), max_length=10)


class TextStatement(_Statement):
    kind: Literal["text"] = "text"
    text: LongText


class MedicationStatement(_Statement):
    kind: Literal["medication"] = "medication"
    name: ShortText
    dose: ShortText | None = None
    route: ShortText | None = None
    frequency: ShortText | None = None
    duration: ShortText | None = None


class DiagnosisStatement(_Statement):
    kind: Literal["diagnosis"] = "diagnosis"
    term: ShortText
    certainty: Literal["confirmed", "suspected", "differential"]


class FindingStatement(_Statement):
    kind: Literal["finding"] = "finding"
    text: LongText
    laterality: Literal["left", "right", "bilateral"] | None = None


AbsenceCategory = Literal["allergies", "medications", "conditions"]
ABSENCE_TEXT: dict[str, str] = {
    "allergies": "No known allergies.",
    "medications": "No current medications.",
    "conditions": "No relevant past medical history.",
}
ABSENCE_SECTION: dict[str, str] = {
    "allergies": "allergies",
    "medications": "current_medications",
    "conditions": "relevant_medical_history",
}


class AbsenceStatement(_Statement):
    """The only way to state confirmed absence; checked against record and evidence."""

    kind: Literal["absence"] = "absence"
    category: AbsenceCategory


Statement = Annotated[
    TextStatement | MedicationStatement | DiagnosisStatement | FindingStatement | AbsenceStatement,
    Field(discriminator="kind"),
]


class NoteSection(_Strict):
    status: SectionStatus
    statements: tuple[Statement, ...] = Field(default=(), max_length=50)

    @model_validator(mode="after")
    def _status_matches_statements(self) -> "NoteSection":
        if self.status == SectionStatus.NOT_DOCUMENTED and self.statements:
            raise ValueError("a not_documented section must not contain statements")
        if self.status != SectionStatus.NOT_DOCUMENTED and not self.statements:
            raise ValueError("a documented or uncertain section needs statements")
        return self


class NoteDraft(_Strict):
    presenting_complaint: NoteSection
    history_of_presenting_complaint: NoteSection
    relevant_medical_history: NoteSection
    current_medications: NoteSection
    allergies: NoteSection
    examination_findings: NoteSection
    assessment: NoteSection
    management_plan: NoteSection
    follow_up_plan: NoteSection

    @model_validator(mode="after")
    def _absence_in_matching_section(self) -> "NoteDraft":
        for name in NOTE_SECTIONS:
            for statement in getattr(self, name).statements:
                if (
                    isinstance(statement, AbsenceStatement)
                    and ABSENCE_SECTION[statement.category] != name
                ):
                    raise ValueError(
                        f"absence of {statement.category} belongs in "
                        f"{ABSENCE_SECTION[statement.category]}"
                    )
        return self

    def sections(self) -> list[tuple[str, NoteSection]]:
        return [(name, getattr(self, name)) for name in NOTE_SECTIONS]


def render_statement(statement: Statement) -> str:
    if isinstance(statement, MedicationStatement):
        parts = [statement.name, statement.dose, statement.route, statement.frequency]
        text = " ".join(part for part in parts if part)
        return f"{text} for {statement.duration}" if statement.duration else text
    if isinstance(statement, DiagnosisStatement):
        prefix = {"confirmed": "", "suspected": "Suspected: ", "differential": "Differential: "}
        return prefix[statement.certainty] + statement.term
    if isinstance(statement, FindingStatement):
        return f"{statement.text} ({statement.laterality})" if statement.laterality else statement.text
    if isinstance(statement, AbsenceStatement):
        return ABSENCE_TEXT[statement.category]
    return statement.text


def render_note_content(draft: NoteDraft) -> dict[str, str]:
    """Render the exact content the clinician approves; missing info stays explicit."""
    content: dict[str, str] = {}
    for name, section in draft.sections():
        if section.status == SectionStatus.NOT_DOCUMENTED:
            content[name] = NOT_DOCUMENTED_TEXT
            continue
        text = "\n".join(render_statement(s) for s in section.statements)
        content[name] = UNCERTAIN_PREFIX + text if section.status == SectionStatus.UNCERTAIN else text
    return content


# ---- Medication changes (reviewed separately from the note text) --------------------

MedicationAction = Literal["new", "change", "discontinue", "existing"]
PERSISTED_MEDICATION_ACTIONS = ("new", "change", "discontinue")
RecordMedicationId = Annotated[str, StringConstraints(pattern=r"^record\.medications\.\d+$")]


class MedicationChange(_Strict):
    """One medication action from the consultation.

    ``new``: explicitly prescribed by the clinician today. ``change``: a dose or
    frequency change to a recorded medication. ``discontinue``: a recorded medication
    the clinician stopped. ``existing``: a recorded medication confirmed as still taken
    (nothing is saved for it). A medication only discussed is not a change at all.
    ``record_source_id`` links change/discontinue/existing to the record item.
    Missing details stay null; the guardrails decide what must be completed.
    """

    action: MedicationAction
    name: ShortText
    strength: ShortText | None = None
    dose: ShortText | None = None
    route: ShortText | None = None
    frequency: ShortText | None = None
    duration: ShortText | None = None
    start_date: date | None = None
    end_date: date | None = None
    record_source_id: RecordMedicationId | None = None
    provenance: Provenance
    evidence: tuple[Evidence, ...] = Field(default=(), max_length=10)


MAX_MEDICATION_CHANGES = 20


class GeneratedNote(NoteDraft):
    """What the model returns: the note draft plus medication changes. The workflow
    stores them separately, so the note text and its approval hash are unchanged."""

    medication_changes: tuple[MedicationChange, ...] = Field(
        default=(), max_length=MAX_MEDICATION_CHANGES
    )


class FollowUpDraft(_Strict):
    follow_up_type: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    requested_interval_value: int = Field(ge=1, le=2_147_483_647)
    requested_interval_unit: Literal["days", "weeks", "months", "years"]
    clinical_reason: LongText
    patient_response: Literal["accepted", "declined", "not_documented"]
    provenance: Provenance
    evidence: tuple[Evidence, ...] = Field(default=(), max_length=10)
