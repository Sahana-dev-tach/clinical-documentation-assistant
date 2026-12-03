"""Generate a draft clinical note with the OpenAI API.

The model only drafts. Its reply is validated here against the existing ``NoteDraft``
schema, then checked by the clinical guardrails and reviewed by the doctor. Nothing in
this module approves, saves, or persists a note.

Privacy: the consultation text and record items are sent to OpenAI. Use synthetic data
only. Nothing here logs the API key, the transcript, or patient information; failures
are reported as short codes.
"""

import json
import logging
from collections.abc import Sequence
from typing import Any

import openai
from openai import AsyncOpenAI
from pydantic import ValidationError

from app.config.settings import Settings
from app.guardrails.context import record_source_texts
from app.prompts import load_prompt
from app.schemas.clinical_context import ClinicalFacts, SourceSegment
from app.schemas.clinical_note import GeneratedNote, Provenance

logger = logging.getLogger(__name__)


class NoteGenerationError(Exception):
    """Generation failed. ``code`` holds no clinical text, so it is safe to return and log."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def build_note_input(segments: Sequence[SourceSegment], facts: ClinicalFacts) -> str:
    """The data the model may use: consultation segments and record items.

    Record items carry the same ``source_id`` and text that the guardrails check quotes
    against. Patient identifiers are not included.
    """
    texts = record_source_texts(facts)

    def category(name: str) -> dict[str, Any]:
        group = getattr(facts, name)
        return {
            "status": group.status.value,
            "items": [
                {"source_id": item.source_id, "text": texts[item.source_id],
                 "status": item.status.value, "record_status": item.record_status}
                for item in group.items
            ],
        }

    return json.dumps({
        "consultation_segments": [{"id": s.id, "text": s.text} for s in segments],
        "patient_record": {
            "allergies": category("allergies"),
            "medications": category("medications"),
            "conditions": category("conditions"),
        },
    })


def parse_note_draft(response: Any) -> GeneratedNote:
    """Turn the model's reply into a validated NoteDraft, or raise NoteGenerationError.

    Nothing is filled in: a missing section or field fails validation.
    """
    if response.status == "incomplete":
        raise NoteGenerationError("generation_incomplete")  # e.g. output token limit hit
    if response.status != "completed":
        raise NoteGenerationError("generation_invalid_response")
    for item in response.output:
        for part in getattr(item, "content", None) or []:
            if part.type == "refusal":
                raise NoteGenerationError("generation_refused")

    try:
        draft = GeneratedNote.model_validate_json(response.output_text)
    except (ValidationError, ValueError):
        raise NoteGenerationError("generation_invalid_response") from None

    # Clinician-authored statements get softer guardrail checks, so the model may never
    # claim that provenance.
    for _, section in draft.sections():
        if any(s.provenance != Provenance.AI_GENERATED for s in section.statements):
            raise NoteGenerationError("generation_invalid_response")
    if any(c.provenance != Provenance.AI_GENERATED for c in draft.medication_changes):
        raise NoteGenerationError("generation_invalid_response")
    return draft


async def generate_note_draft(
    segments: Sequence[SourceSegment], facts: ClinicalFacts, settings: Settings | None = None
) -> GeneratedNote:
    """Ask the configured OpenAI model for one draft note. Raises NoteGenerationError."""
    settings = settings or Settings()
    if settings.openai_api_key is None or not settings.openai_model:
        raise NoteGenerationError("generation_not_configured")

    request: dict[str, Any] = {
        "model": settings.openai_model,
        "instructions": load_prompt("clinical_note_prompt"),
        "input": build_note_input(segments, facts),
        # Structured output: ask for JSON matching the existing NoteDraft schema. strict
        # is off because strict mode does not accept every part of this schema; the
        # reply is validated with NoteDraft in parse_note_draft either way.
        "text": {"format": {
            "type": "json_schema",
            "name": "note_draft",
            "schema": GeneratedNote.model_json_schema(),
            "strict": False,
        }},
        "max_output_tokens": settings.openai_max_output_tokens,
        "store": False,  # do not keep the request on OpenAI's side
    }
    if settings.openai_temperature is not None:
        request["temperature"] = settings.openai_temperature

    try:
        async with AsyncOpenAI(
            api_key=settings.openai_api_key.get_secret_value(),
            timeout=settings.openai_timeout_seconds,
            max_retries=settings.openai_max_retries,
        ) as client:
            response = await client.responses.create(**request)
    except Exception as exc:  # noqa: BLE001 - every failure becomes a safe code
        code = _error_code(exc)
        logger.warning("Note generation failed: %s (%s).", code, type(exc).__name__)
        raise NoteGenerationError(code) from None

    try:
        return parse_note_draft(response)
    except NoteGenerationError as exc:
        logger.warning("Note generation failed: %s.", exc.code)
        raise


def _error_code(exc: Exception) -> str:
    # APITimeoutError is a kind of APIConnectionError, so it is checked first.
    if isinstance(exc, openai.APITimeoutError):
        return "generation_timeout"
    if isinstance(exc, openai.RateLimitError):
        return "generation_rate_limited"
    if isinstance(exc, (openai.AuthenticationError, openai.PermissionDeniedError)):
        return "generation_auth_failed"
    if isinstance(exc, (openai.BadRequestError, openai.NotFoundError)):
        return "generation_request_rejected"  # e.g. an unknown model name
    if isinstance(exc, (openai.APIConnectionError, openai.APIStatusError)):
        return "generation_service_error"
    return "generation_failed"
