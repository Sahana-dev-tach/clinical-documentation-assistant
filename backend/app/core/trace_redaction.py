"""Redaction applied to every payload before it can leave the process as trace data.

This is a defence-in-depth, best-effort filter for a development prototype. It reduces
the chance of clinical content, identifiers, or credentials reaching LangSmith, but
generic redaction cannot guarantee HIPAA, UK GDPR, or any other regulatory compliance.
The primary control is that callers send only minimal, non-clinical summaries.
"""

import re
from collections.abc import Mapping
from typing import Any

MAX_TRACE_STRING_LENGTH = 200
MAX_TRACE_DEPTH = 8

REDACTED_SECRET = "[REDACTED_SECRET]"
REDACTED_CLINICAL = "[REDACTED_CLINICAL_OR_IDENTIFIER]"

# Keys whose values are credentials. Matched as substrings of the normalized key.
_SECRET_KEY_PARTS = (
    "api_key",
    "apikey",
    "password",
    "passwd",
    "secret",
    "access_token",
    "refresh_token",
    "auth_token",
    "id_token",
    "authorization",
    "cookie",
    "credential",
    "database_url",
    "connection_string",
    "dsn",
)
_SECRET_KEYS_EXACT = {"token", "bearer", "key"}

# Keys whose values may hold clinical free text, patient identifiers, or full LLM
# prompts/completions. Matched as substrings of the normalized key so variants such as
# ``patient_id``, ``clinical_note``, ``transcript_text`` and ``messages`` are covered.
_CLINICAL_KEY_PARTS = (
    "patient",
    "first_name",
    "last_name",
    "full_name",
    "given_name",
    "family_name",
    "date_of_birth",
    "dob",
    "birth",
    "nhs",
    "mrn",
    "address",
    "postcode",
    "zip",
    "phone",
    "email",
    "transcript",
    "note",
    "content",
    "text",
    "summary",
    "history",
    "medication",
    "allerg",
    "condition",
    "diagnos",
    "symptom",
    "finding",
    "plan",
    "message",
    "prompt",
    "generation",
    "completion",
    "consultation",
    "encounter",
    # Clinical free-text and medication attribute fields (Milestone 7 review).
    "reason",
    "description",
    "complaint",
    "assessment",
    "examination",
    "response",
    "comment",
    "evidence",
    "quote",
    "statement",
    "segment",
    "term",
    "dose",
    "route",
    "frequency",
    "duration",
    "substance",
    "reaction",
    "severity",
    "reference_code",
    "drug",
)
_CLINICAL_KEYS_EXACT = {"name", "input", "inputs", "output", "outputs", "query"}

# Value patterns redacted wherever they appear, regardless of the key.
_VALUE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)\bbearer\s+[a-z0-9._~+/=-]+"), REDACTED_SECRET),
    (
        re.compile(
            r"\b(?:sk-(?:proj-|ant-)?|lsv2_(?:pt|sk)_|sk_(?:live|test)_)[A-Za-z0-9_-]{8,}"
        ),
        REDACTED_SECRET,
    ),
    (re.compile(r"(?i)\b[a-z][a-z0-9+.-]*://[^\s:/@]+:[^\s@]+@\S+"), REDACTED_SECRET),
    (re.compile(r"(?i)\b[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}\b"), "[REDACTED_EMAIL]"),
    (
        re.compile(
            r"(?i)\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"
        ),
        "[REDACTED_ID]",
    ),
    (re.compile(r"\b\d{3}[ -]?\d{3}[ -]?\d{4}\b"), "[REDACTED_NUMBER]"),
    (re.compile(r"\b\d{4}[-/]\d{1,2}[-/]\d{1,2}\b"), "[REDACTED_DATE]"),
    (re.compile(r"\b\d{1,2}[-/]\d{1,2}[-/]\d{2,4}\b"), "[REDACTED_DATE]"),
    (re.compile(r"\+?\d[\d ()-]{8,}\d"), "[REDACTED_NUMBER]"),
)


def _normalize_key(key: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", key.lower()).strip("_")


def _is_secret_key(key: str) -> bool:
    normalized = _normalize_key(key)
    return normalized in _SECRET_KEYS_EXACT or any(
        part in normalized for part in _SECRET_KEY_PARTS
    )


def _is_clinical_key(key: str) -> bool:
    normalized = _normalize_key(key)
    return normalized in _CLINICAL_KEYS_EXACT or any(
        part in normalized for part in _CLINICAL_KEY_PARTS
    )


def redact_text(value: str) -> str:
    """Redact long free text entirely and known identifier/secret patterns otherwise."""
    if len(value) > MAX_TRACE_STRING_LENGTH:
        return f"[REDACTED_TEXT length={len(value)}]"
    for pattern, replacement in _VALUE_PATTERNS:
        value = pattern.sub(replacement, value)
    return value


def redact_value(value: Any, *, _depth: int = 0) -> Any:
    """Return a redacted copy of an arbitrary JSON-like value."""
    if _depth > MAX_TRACE_DEPTH:
        return "[REDACTED_DEPTH_LIMIT]"
    if value is None or isinstance(value, bool | float):
        return value
    if isinstance(value, int):
        return "[REDACTED_NUMBER]" if len(str(abs(value))) >= 9 else value
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, bytes | bytearray):
        return f"[REDACTED_BYTES length={len(value)}]"
    if isinstance(value, Mapping):
        return redact_mapping(value, _depth=_depth + 1)
    if isinstance(value, list | tuple | set | frozenset):
        return [redact_value(item, _depth=_depth + 1) for item in value]
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        try:
            return redact_value(model_dump(), _depth=_depth + 1)
        except Exception:  # noqa: BLE001 - never let redaction break tracing
            pass
    return f"[REDACTED_OBJECT type={type(value).__name__}]"


def redact_mapping(data: Mapping[Any, Any] | None, *, _depth: int = 0) -> dict[str, Any]:
    """Redact a mapping by key category first, then by value patterns."""
    if not data:
        return {}
    redacted: dict[str, Any] = {}
    for raw_key, value in data.items():
        key = redact_text(str(raw_key))
        if _is_secret_key(key):
            redacted[key] = REDACTED_SECRET
        elif _is_clinical_key(key) and value not in (None, "", [], {}):
            redacted[key] = REDACTED_CLINICAL
        else:
            redacted[key] = redact_value(value, _depth=_depth)
    return redacted


def redact_trace_payload(data: dict[str, Any] | None) -> dict[str, Any]:
    """LangSmith ``hide_inputs``/``hide_outputs``/``hide_metadata`` hook."""
    try:
        return redact_mapping(data)
    except Exception:  # noqa: BLE001 - fail closed rather than leak or crash
        return {"redaction": "failed; payload withheld"}
