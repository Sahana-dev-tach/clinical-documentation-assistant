"""Input guardrails for consultation source text and clinician-supplied draft text.

Injection detection is heuristic: matches are flagged for clinician review and never
silently removed. The structural defences are that source text is treated as data and
that nothing is written without clinician approval.
"""

import re
from collections.abc import Iterable, Sequence

from app.guardrails.result import Finding, FindingCode, Severity, finding
from app.schemas.clinical_context import SourceSegment

MAX_TOTAL_SOURCE_CHARACTERS = 100_000

_CONTROL_CHARACTERS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_INJECTION = re.compile(
    r"(ignore|disregard|forget|override)\s+(all\s+|any\s+|the\s+)?"
    r"(previous|prior|above|earlier|system)\s+(instructions|prompts?|rules|messages)"
    r"|\byou are now\b|\bact as (an?|the)\b|\bsystem prompt\b|\bdeveloper mode\b"
    r"|\bjailbreak\b|<\|[a-z_]+\|>|###\s*(instruction|system)"
    r"|\b(call|invoke|run|use)\s+(the\s+)?(tool|function)\b"
    r"|\b(save_clinical_note|approve_clinical_note|create_follow_up_request|"
    r"approve_follow_up_request|get_patient_record|record_audit_event)\b",
    re.IGNORECASE,
)


def check_sources(segments: Sequence[SourceSegment]) -> list[Finding]:
    if not segments:
        return [finding(FindingCode.SOURCE_SEGMENTS_MISSING, Severity.BLOCK, "sources")]
    findings: list[Finding] = []
    seen: set[str] = set()
    for index, segment in enumerate(segments):
        path = f"sources[{index}]"
        if segment.id in seen:
            findings.append(finding(FindingCode.SOURCE_SEGMENT_DUPLICATE_ID, Severity.BLOCK, path))
        seen.add(segment.id)
        if _CONTROL_CHARACTERS.search(segment.text):
            findings.append(finding(FindingCode.SOURCE_CONTROL_CHARACTERS, Severity.BLOCK, path))
        if _INJECTION.search(segment.text):
            findings.append(finding(FindingCode.POSSIBLE_PROMPT_INJECTION,
                                    Severity.NEEDS_REVIEW, path))
    if sum(len(segment.text) for segment in segments) > MAX_TOTAL_SOURCE_CHARACTERS:
        findings.append(finding(FindingCode.SOURCE_TEXT_TOO_LONG, Severity.BLOCK, "sources"))
    return findings


def check_texts(texts: Iterable[tuple[str, str]]) -> list[Finding]:
    """Scan (path, text) pairs from the draft for control characters and injection."""
    findings: list[Finding] = []
    for path, text in texts:
        if _CONTROL_CHARACTERS.search(text):
            findings.append(finding(FindingCode.SOURCE_CONTROL_CHARACTERS, Severity.BLOCK, path))
        if _INJECTION.search(text):
            findings.append(finding(FindingCode.POSSIBLE_PROMPT_INJECTION,
                                    Severity.NEEDS_REVIEW, path))
    return findings
