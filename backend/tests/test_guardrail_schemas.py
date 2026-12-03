"""Step 2: result types and structured note schemas."""

import ast
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.guardrails.result import (
    Decision,
    FindingCode,
    GuardrailReport,
    Severity,
    finding,
)
from app.schemas.clinical_note import (
    NOT_DOCUMENTED_TEXT,
    NOTE_SECTIONS,
    UNCERTAIN_PREFIX,
    NoteSection,
    render_note_content,
)
from tests.synthetic_clinical import documented, draft, supported_draft, text

MCP_NOTES = Path(__file__).resolve().parents[2] / "mcp-server" / "services" / "clinical_notes.py"


def test_backend_note_sections_match_mcp_server_contract() -> None:
    tree = ast.parse(MCP_NOTES.read_text(encoding="utf-8"))
    server_sections = next(
        ast.literal_eval(node.value)
        for node in tree.body
        if isinstance(node, ast.Assign)
        and any(getattr(t, "id", None) == "NOTE_SECTIONS" for t in node.targets)
    )
    assert NOTE_SECTIONS == server_sections


def test_render_produces_exact_nine_section_content_with_explicit_missing_text() -> None:
    content = render_note_content(supported_draft())

    assert tuple(content) == NOTE_SECTIONS
    assert all(isinstance(value, str) and value for value in content.values())
    assert content["allergies"] == NOT_DOCUMENTED_TEXT
    assert content["current_medications"] == (
        "Amoxicillin 500mg oral three times daily for 5 days"
    )
    assert content["assessment"] == "Suspected: Pneumonia"
    assert content["examination_findings"] == "Crackles at the left base (left)"


def test_uncertain_section_is_rendered_with_explicit_marker() -> None:
    note = draft(assessment=documented(text("Cause unclear"), status="uncertain"))

    assert render_note_content(note)["assessment"].startswith(UNCERTAIN_PREFIX)


@pytest.mark.parametrize(
    "section",
    [
        {"status": "not_documented", "statements": [text("Synthetic")]},
        {"status": "documented", "statements": []},
        {"status": "documented", "statements": [{"kind": "medication", "provenance": "ai_generated"}]},
        {"status": "documented", "statements": [text("Synthetic") | {"unexpected": 1}]},
        {"status": "documented", "statements": [text("   ")]},
    ],
)
def test_invalid_sections_are_rejected(section: dict) -> None:
    with pytest.raises(ValidationError):
        NoteSection.model_validate(section)


def test_draft_rejects_missing_and_unknown_sections() -> None:
    with pytest.raises(ValidationError):
        draft(unknown_section={"status": "not_documented"})
    body = {name: {"status": "not_documented"} for name in NOTE_SECTIONS[:-1]}
    with pytest.raises(ValidationError):
        from app.schemas.clinical_note import NoteDraft

        NoteDraft.model_validate(body)


def test_absence_must_be_in_its_matching_section() -> None:
    with pytest.raises(ValidationError, match="belongs in allergies"):
        draft(assessment=documented({"kind": "absence", "category": "allergies",
                                     "provenance": "ai_generated"}))


def test_finding_ids_are_deterministic_and_report_takes_worst_severity() -> None:
    a = finding(FindingCode.EVIDENCE_MISSING, Severity.BLOCK, "assessment.statements[0]")
    b = finding(FindingCode.EVIDENCE_MISSING, Severity.BLOCK, "assessment.statements[0]")
    review = finding(FindingCode.NEGATED_EVIDENCE, Severity.NEEDS_REVIEW, "x")

    assert a.id == b.id and len(a.id) == 16
    assert GuardrailReport.from_findings([]).decision == Decision.PASS
    assert GuardrailReport.from_findings([review]).decision == Decision.NEEDS_REVIEW
    assert GuardrailReport.from_findings([review, a]).decision == Decision.BLOCK
    assert GuardrailReport.from_findings([a, b]).findings == (a,)
    assert GuardrailReport.from_findings([review, a]).review_finding_ids == {review.id}
