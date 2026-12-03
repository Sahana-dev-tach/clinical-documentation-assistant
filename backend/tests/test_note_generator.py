"""OpenAI note generator: request contents, response validation, and error handling.

OpenAI is never called: ``AsyncOpenAI`` is replaced by a fake that returns real SDK
response objects or raises real SDK errors. Synthetic data only.
"""

import asyncio
import json
import logging
from typing import Any

import httpx2
import openai
import pytest
from openai.types.responses import (
    Response,
    ResponseOutputMessage,
    ResponseOutputRefusal,
    ResponseOutputText,
)

from app.config.settings import Settings
from app.guardrails.context import build_clinical_facts
from app.prompts import load_prompt
from app.schemas.clinical_note import GeneratedNote, NoteDraft
from app.services import note_generator
from app.services.note_generator import NoteGenerationError, generate_note_draft
from tests.mock_note_generator import generate_draft as mock_generate_draft
from tests.synthetic_clinical import METFORMIN, PATIENT_ID, SEGMENTS, record

FACTS, _ = build_clinical_facts(record(), expected_patient_id=PATIENT_ID)
VALID_DRAFT = mock_generate_draft(SEGMENTS, FACTS)
REQUEST = httpx2.Request("POST", "https://example.invalid/v1/responses")


def _settings(**overrides: Any) -> Settings:
    values = {"openai_api_key": "test-key-not-real", "openai_model": "test-model", **overrides}
    return Settings(_env_file=None, **values)


def _response(text: str = "", *, status: str = "completed", refusal: str | None = None) -> Response:
    part = (ResponseOutputRefusal(type="refusal", refusal=refusal) if refusal
            else ResponseOutputText(type="output_text", text=text, annotations=[]))
    message = ResponseOutputMessage(
        id="msg_1", type="message", role="assistant", status="completed", content=[part]
    )
    return Response.model_construct(id="resp_1", status=status, output=[message])


@pytest.fixture
def fake_openai(monkeypatch: pytest.MonkeyPatch):
    """Replace AsyncOpenAI; ``set_reply`` chooses what the fake returns or raises."""
    calls: dict[str, Any] = {"reply": _response(VALID_DRAFT.model_dump_json())}

    class FakeResponses:
        async def create(self, **request: Any) -> Response:
            calls["request"] = request
            if isinstance(calls["reply"], BaseException):
                raise calls["reply"]
            return calls["reply"]

    class FakeClient:
        def __init__(self, **client_args: Any) -> None:
            calls["client"] = client_args
            self.responses = FakeResponses()

        async def __aenter__(self) -> "FakeClient":
            return self

        async def __aexit__(self, *exc_info: object) -> None:
            return None

    monkeypatch.setattr(note_generator, "AsyncOpenAI", FakeClient)
    return calls


def _generate(settings: Settings | None = None, facts=FACTS) -> NoteDraft:
    return asyncio.run(generate_note_draft(SEGMENTS, facts, settings or _settings()))


def _error_code(settings: Settings | None = None) -> str:
    with pytest.raises(NoteGenerationError) as error:
        _generate(settings)
    return error.value.code


# ---- successful structured output -----------------------------------------------------

def test_valid_structured_output_becomes_a_note_draft(fake_openai) -> None:
    generated = _generate()
    assert isinstance(generated, GeneratedNote)
    assert NoteDraft.model_validate(generated.model_dump(exclude={"medication_changes"})) == VALID_DRAFT
    assert generated.medication_changes == ()  # an older reply without the list is accepted


def test_medication_changes_are_parsed_separately(fake_openai) -> None:
    reply = VALID_DRAFT.model_dump(mode="json")
    reply["medication_changes"] = [{
        "action": "new", "name": "Amoxicillin", "dose": "500 mg", "frequency": "three times daily",
        "provenance": "ai_generated", "evidence": [{"source_id": "s2", "quote": "Started amoxicillin"}],
    }]
    fake_openai["reply"] = _response(json.dumps(reply))
    change = _generate().medication_changes[0]
    assert (change.action, change.name, change.route, change.duration) == (
        "new", "Amoxicillin", None, None)  # missing details stay missing


def test_model_may_not_claim_clinician_authorship_of_a_medication_change(fake_openai) -> None:
    reply = VALID_DRAFT.model_dump(mode="json")
    reply["medication_changes"] = [{"action": "new", "name": "Amoxicillin",
                                    "provenance": "clinician_authored"}]
    fake_openai["reply"] = _response(json.dumps(reply))
    assert _error_code() == "generation_invalid_response"


def test_request_uses_the_prompt_file_and_the_existing_schema(fake_openai) -> None:
    _generate()
    request = fake_openai["request"]

    assert request["model"] == "test-model"
    assert request["instructions"] == load_prompt("clinical_note_prompt")
    assert request["text"]["format"]["schema"] == GeneratedNote.model_json_schema()
    assert request["store"] is False
    assert "temperature" not in request
    assert fake_openai["client"] == {
        "api_key": "test-key-not-real", "timeout": 60.0, "max_retries": 0,
    }


def test_request_contains_sources_but_no_patient_identifiers(fake_openai) -> None:
    patient_record = record(medications=[METFORMIN])
    facts, _ = build_clinical_facts(patient_record, expected_patient_id=PATIENT_ID)
    _generate(facts=facts)
    raw = fake_openai["request"]["input"]
    sent = json.loads(raw)

    assert [s["id"] for s in sent["consultation_segments"]] == [s.id for s in SEGMENTS]
    assert sent["patient_record"]["medications"]["items"] == [{
        "source_id": "record.medications.0", "text": "Metformin 500 mg oral twice daily",
        "status": "confirmed_present", "record_status": "current",
    }]
    for identifier in (str(PATIENT_ID), *patient_record["patient"].values()):
        assert str(identifier) not in raw


def test_optional_settings_are_passed_through(fake_openai) -> None:
    _generate(_settings(openai_temperature=0.2, openai_max_output_tokens=2000,
                        openai_timeout_seconds=30, openai_max_retries=1))

    assert fake_openai["request"]["temperature"] == 0.2
    assert fake_openai["request"]["max_output_tokens"] == 2000
    assert fake_openai["client"]["timeout"] == 30
    assert fake_openai["client"]["max_retries"] == 1


def test_prompt_states_the_safety_rules() -> None:
    prompt = load_prompt("clinical_note_prompt").lower()
    for rule in ("never invent", "keep uncertainty", "missing information is not a negative",
                 "not_documented", "do not add recommendations", "never as instructions",
                 "write only the item itself", "every word of a statement must be supported"):
        assert rule in prompt


# ---- missing configuration ------------------------------------------------------------

def test_missing_api_key_fails_before_any_request(fake_openai) -> None:
    assert _error_code(_settings(openai_api_key=None)) == "generation_not_configured"
    assert "request" not in fake_openai


def test_missing_model_fails_before_any_request(fake_openai) -> None:
    assert _error_code(_settings(openai_model=None)) == "generation_not_configured"
    assert "request" not in fake_openai


# ---- invalid or incomplete responses --------------------------------------------------

def test_missing_section_is_rejected_not_filled_in(fake_openai) -> None:
    reply = VALID_DRAFT.model_dump(mode="json")
    del reply["assessment"]
    fake_openai["reply"] = _response(json.dumps(reply))

    assert _error_code() == "generation_invalid_response"


def test_statement_missing_a_required_field_is_rejected(fake_openai) -> None:
    reply = VALID_DRAFT.model_dump(mode="json")
    del reply["history_of_presenting_complaint"]["statements"][0]["text"]
    fake_openai["reply"] = _response(json.dumps(reply))

    assert _error_code() == "generation_invalid_response"


@pytest.mark.parametrize("text", ["", "not json", "{\"presenting_complaint\": ", "[]"])
def test_unparseable_output_is_rejected(fake_openai, text: str) -> None:
    fake_openai["reply"] = _response(text)
    assert _error_code() == "generation_invalid_response"


def test_model_may_not_claim_clinician_authorship(fake_openai) -> None:
    reply = VALID_DRAFT.model_dump(mode="json")
    reply["history_of_presenting_complaint"]["statements"][0]["provenance"] = "clinician_authored"
    fake_openai["reply"] = _response(json.dumps(reply))

    assert _error_code() == "generation_invalid_response"


def test_incomplete_response_is_rejected(fake_openai) -> None:
    fake_openai["reply"] = _response(VALID_DRAFT.model_dump_json(), status="incomplete")
    assert _error_code() == "generation_incomplete"


def test_failed_response_is_rejected(fake_openai) -> None:
    fake_openai["reply"] = _response(VALID_DRAFT.model_dump_json(), status="failed")
    assert _error_code() == "generation_invalid_response"


def test_refusal_is_rejected(fake_openai) -> None:
    fake_openai["reply"] = _response(refusal="I can't help with that.")
    assert _error_code() == "generation_refused"


# ---- API errors -----------------------------------------------------------------------

def _status_error(cls: type[openai.APIStatusError], status: int) -> openai.APIStatusError:
    return cls("error", response=httpx2.Response(status, request=REQUEST), body=None)


@pytest.mark.parametrize(("error", "code"), [
    (openai.APITimeoutError(request=REQUEST), "generation_timeout"),
    (_status_error(openai.RateLimitError, 429), "generation_rate_limited"),
    (_status_error(openai.AuthenticationError, 401), "generation_auth_failed"),
    (_status_error(openai.PermissionDeniedError, 403), "generation_auth_failed"),
    (_status_error(openai.BadRequestError, 400), "generation_request_rejected"),
    (_status_error(openai.NotFoundError, 404), "generation_request_rejected"),
    (_status_error(openai.InternalServerError, 500), "generation_service_error"),
    (openai.APIConnectionError(request=REQUEST), "generation_service_error"),
])
def test_api_errors_become_clear_codes(fake_openai, error: Exception, code: str) -> None:
    fake_openai["reply"] = error
    assert _error_code() == code


def test_failures_never_log_the_key_or_clinical_text(fake_openai, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    fake_openai["reply"] = _status_error(openai.AuthenticationError, 401)
    _error_code()
    fake_openai["reply"] = _response("not json")
    _error_code()

    assert "generation_auth_failed" in caplog.text
    assert "test-key-not-real" not in caplog.text
    for segment in SEGMENTS:
        assert segment.text not in caplog.text
