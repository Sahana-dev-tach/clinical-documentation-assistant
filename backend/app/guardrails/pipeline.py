"""Run input, context, and output guardrails in order and fail closed.

Pure and deterministic: no network or LLM calls. Traces carry only decision and codes.
"""

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from app.core.tracing import traced_operation
from app.guardrails.context import build_clinical_facts, record_source_texts
from app.guardrails.input_checks import check_sources, check_texts
from app.guardrails.medication_checks import check_medication_changes
from app.guardrails.output_checks import check_follow_up, check_note
from app.guardrails.result import Finding, FindingCode, GuardrailReport, Severity, finding
from app.schemas.clinical_context import ClinicalFacts, SourceSegment
from app.schemas.clinical_note import (
    FollowUpDraft,
    MedicationChange,
    NoteDraft,
    render_note_content,
    render_statement,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class NoteGuardrailOutcome:
    report: GuardrailReport
    content: dict[str, str]


def _safely(stage: str, check: Callable[[], list[Finding]]) -> list[Finding]:
    try:
        return check()
    except Exception as exc:  # noqa: BLE001 - any failure must block, never pass
        logger.error("Guardrail stage '%s' failed with %s.", stage, type(exc).__name__)
        return [finding(FindingCode.GUARDRAIL_CHECK_FAILED, Severity.BLOCK, f"pipeline.{stage}")]


def _context(
    record: Mapping[str, Any], patient_id: UUID, segments: Sequence[SourceSegment]
) -> tuple[ClinicalFacts | None, dict[str, str], list[Finding]]:
    holder: dict[str, Any] = {}

    def run() -> list[Finding]:
        facts, findings = build_clinical_facts(record, expected_patient_id=patient_id)
        holder["facts"] = facts
        return findings

    findings = _safely("context", run)
    facts = holder.get("facts")
    sources = {segment.id: segment.text for segment in segments}
    if facts is not None:
        sources.update(record_source_texts(facts))
    return facts, sources, findings


def run_note_guardrails(
    *,
    draft: NoteDraft,
    segments: Sequence[SourceSegment],
    record: Mapping[str, Any],
    patient_id: UUID,
) -> NoteGuardrailOutcome:
    with traced_operation(
        "guardrails.clinical_note",
        inputs={"segment_count": len(segments)},
        metadata={"component": "guardrails"},
        tags=["guardrails"],
    ) as run:
        findings = _safely("input", lambda: check_sources(segments) + check_texts(
            (f"{name}.statements[{i}]", render_statement(s))
            for name, section in draft.sections()
            for i, s in enumerate(section.statements)
        ))
        facts, sources, context_findings = _context(record, patient_id, segments)
        findings += context_findings
        if facts is not None:
            findings += _safely("output", lambda: check_note(draft, facts, sources))
        report = GuardrailReport.from_findings(findings)
        run.end(outputs=report.trace_summary())
    return NoteGuardrailOutcome(report=report, content=render_note_content(draft))


def run_follow_up_guardrails(
    *,
    draft: FollowUpDraft,
    segments: Sequence[SourceSegment],
    record: Mapping[str, Any],
    patient_id: UUID,
) -> GuardrailReport:
    with traced_operation(
        "guardrails.follow_up_request",
        inputs={"segment_count": len(segments)},
        metadata={"component": "guardrails"},
        tags=["guardrails"],
    ) as run:
        findings = _safely("input", lambda: check_sources(segments) + check_texts(
            [("follow_up.follow_up_type", draft.follow_up_type),
             ("follow_up.clinical_reason", draft.clinical_reason)]
        ))
        facts, sources, context_findings = _context(record, patient_id, segments)
        findings += context_findings
        if facts is not None:
            findings += _safely("output", lambda: check_follow_up(draft, sources))
        report = GuardrailReport.from_findings(findings)
        run.end(outputs=report.trace_summary())
    return report


def run_medication_guardrails(
    *,
    changes: Sequence[MedicationChange],
    segments: Sequence[SourceSegment],
    record: Mapping[str, Any],
    patient_id: UUID,
) -> tuple[GuardrailReport, list[dict[str, Any]]]:
    """Check medication changes against the sources and the record.

    Returns the report (codes only) and the possible allergy conflicts, with the
    recorded substance and reaction, for display to the clinician.
    """
    with traced_operation(
        "guardrails.medication_changes",
        inputs={"change_count": len(changes)},
        metadata={"component": "guardrails"},
        tags=["guardrails"],
    ) as run:
        holder: dict[str, Any] = {"conflicts": []}
        findings = _safely("input", lambda: check_texts(
            (f"medication_changes[{i}].name", c.name) for i, c in enumerate(changes)
        ))
        # Context findings (wrong patient, conflicting allergy rows) are already in the
        # note report; repeating them here would ask for the same acknowledgement twice.
        facts, sources, _ = _context(record, patient_id, segments)
        if facts is None and changes:
            findings.append(finding(FindingCode.GUARDRAIL_CHECK_FAILED, Severity.BLOCK,
                                    "pipeline.medication"))
        if facts is not None and changes:
            def output() -> list[Finding]:
                found, holder["conflicts"] = check_medication_changes(changes, facts, sources)
                return found
            findings += _safely("medication", output)
        report = GuardrailReport.from_findings(findings)
        run.end(outputs=report.trace_summary())
    return report, holder["conflicts"]
