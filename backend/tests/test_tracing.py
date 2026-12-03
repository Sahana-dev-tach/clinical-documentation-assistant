"""Offline tests for LangSmith tracing configuration, MCP traces, and redaction.

A real ``langsmith.Client`` is used with a fake HTTP session, so assertions inspect the
exact bytes that would be uploaded. No network calls are made. All values are synthetic.
"""

import asyncio
import json
from collections.abc import Generator
from types import SimpleNamespace
from typing import Any

import langsmith
import pytest
import requests
from langsmith import utils as ls_utils

from app.config.settings import Settings
from app.core.trace_redaction import (
    REDACTED_CLINICAL,
    REDACTED_SECRET,
    redact_trace_payload,
)
from app.core.tracing import (
    build_langsmith_client,
    configure_tracing,
    traced_operation,
)
from app.mcp_client.client import MCPClientService, MCPToolExecutionError

# Synthetic sensitive markers. None of these may appear in any uploaded trace payload.
SYNTHETIC_API_KEY = "lsv2_pt_SYNTHETICKEY0000000000000000"
SYNTHETIC_PATIENT_ID = "0f8fad5b-d9cb-469f-a165-70867728950e"
SYNTHETIC_NAME = "Testy McSynthetic"
SYNTHETIC_NHS_NUMBER = "999 000 1234"
SYNTHETIC_DOB = "1970-01-01"
SYNTHETIC_EMAIL = "synthetic.patient@example.invalid"
SYNTHETIC_NOTE = "SYNTHETIC-NOTE-MARKER fictional cough for three days. " * 10
SYNTHETIC_PASSWORD = "SYNTHETIC-PASSWORD-MARKER"
SENSITIVE_MARKERS = [
    SYNTHETIC_API_KEY,
    SYNTHETIC_PATIENT_ID,
    SYNTHETIC_NAME,
    SYNTHETIC_NHS_NUMBER,
    SYNTHETIC_DOB,
    SYNTHETIC_EMAIL,
    "SYNTHETIC-NOTE-MARKER",
    SYNTHETIC_PASSWORD,
]


class RecordingSession(requests.Session):
    """``requests.Session`` that records LangSmith API calls instead of sending them."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[tuple[str, str, bytes]] = []

    def request(self, method: str, url: str, *args: Any, **kwargs: Any) -> Any:
        data = kwargs.get("data") or b""
        if isinstance(data, str):
            data = data.encode()
        self.calls.append((method, url, bytes(data)))
        return SimpleNamespace(
            status_code=200,
            headers={},
            text="{}",
            content=b"{}",
            json=lambda: {},
            raise_for_status=lambda: None,
        )

    def run_payloads(self) -> list[dict[str, Any]]:
        return [json.loads(body) for _, url, body in self.calls if "/runs" in url and body]

    def uploaded_text(self) -> str:
        return "\n".join(body.decode("utf-8", "replace") for _, _, body in self.calls)


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "langsmith_tracing": True,
        "langsmith_api_key": SYNTHETIC_API_KEY,
        "langsmith_project": "synthetic-test-project",
        "langsmith_endpoint": "http://langsmith.invalid",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


@pytest.fixture(autouse=True)
def reset_global_tracing() -> Generator[None, None, None]:
    yield
    langsmith.configure(
        client=None, enabled=False, project_name=None, tags=None, metadata=None
    )


@pytest.fixture
def recording_session() -> RecordingSession:
    session = RecordingSession()
    settings = _settings()
    client = build_langsmith_client(
        settings, session=session, auto_batch_tracing=False
    )
    status = configure_tracing(settings, client=client)
    assert status.enabled
    return session


class FakeSDKClient:
    """Stands in for the MCP SDK client; returns synthetic sensitive data."""

    def __init__(self, *, tool_error: bool = False) -> None:
        self.tool_error = tool_error

    async def list_tools(self) -> SimpleNamespace:
        return SimpleNamespace(
            tools=[
                SimpleNamespace(
                    name="get_patient_record",
                    description="Synthetic read tool.",
                    input_schema={
                        "type": "object",
                        "properties": {"patient_id": {"type": "string"}},
                        "required": ["patient_id"],
                    },
                )
            ]
        )

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> SimpleNamespace:
        return SimpleNamespace(
            is_error=self.tool_error,
            structured_content={
                "patient_id": arguments["patient_id"],
                "full_name": SYNTHETIC_NAME,
                "nhs_number": SYNTHETIC_NHS_NUMBER,
                "date_of_birth": SYNTHETIC_DOB,
                "email": SYNTHETIC_EMAIL,
                "latest_note": SYNTHETIC_NOTE,
            },
        )


def _mcp_service(fake: FakeSDKClient) -> MCPClientService:
    service = MCPClientService("http://mcp.invalid/mcp")
    service._client = fake  # type: ignore[assignment] - offline SDK stand-in
    return service


def _assert_no_sensitive_markers(text: str) -> None:
    for marker in SENSITIVE_MARKERS:
        assert marker not in text, f"sensitive synthetic value leaked: {marker!r}"


# 1. Configuration loading -------------------------------------------------------------


def test_tracing_settings_load_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", SYNTHETIC_API_KEY)
    monkeypatch.setenv("LANGSMITH_PROJECT", "synthetic-env-project")
    monkeypatch.setenv("LANGSMITH_ENDPOINT", "https://eu.api.smith.langchain.com")

    settings = Settings(_env_file=None)

    assert settings.langsmith_tracing is True
    assert settings.langsmith_project == "synthetic-env-project"
    assert str(settings.langsmith_endpoint).startswith("https://eu.api.smith.langchain.com")
    assert settings.langsmith_api_key is not None
    assert settings.langsmith_api_key.get_secret_value() == SYNTHETIC_API_KEY
    assert SYNTHETIC_API_KEY not in repr(settings)
    assert SYNTHETIC_API_KEY not in str(settings.model_dump())


def test_tracing_is_disabled_by_default() -> None:
    settings = Settings(_env_file=None, langsmith_tracing=False)
    assert settings.langsmith_api_key is None
    assert configure_tracing(settings).enabled is False


def test_enabled_tracing_configures_project_and_does_not_log_key(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("DEBUG")
    status = configure_tracing(_settings(), client=build_langsmith_client(
        _settings(), session=RecordingSession(), auto_batch_tracing=False
    ))

    assert status.enabled is True
    assert status.project_name == "synthetic-test-project"
    assert ls_utils.tracing_is_enabled() is True
    assert SYNTHETIC_API_KEY not in caplog.text


# 2. Tracing can be disabled -----------------------------------------------------------


def test_disabled_tracing_sends_nothing_and_app_still_works(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = RecordingSession()
    langsmith.configure(
        client=build_langsmith_client(_settings(), session=session, auto_batch_tracing=False)
    )
    # Even a stray process-level flag must not enable tracing once settings disable it.
    monkeypatch.setenv("LANGSMITH_TRACING", "true")

    status = configure_tracing(_settings(langsmith_tracing=False))
    result = asyncio.run(
        _mcp_service(FakeSDKClient()).call_tool(
            "get_patient_record", {"patient_id": SYNTHETIC_PATIENT_ID}
        )
    )

    assert status.enabled is False
    assert ls_utils.tracing_is_enabled() is False
    assert result["patient_id"] == SYNTHETIC_PATIENT_ID  # behaviour unchanged
    assert session.calls == []


def test_missing_api_key_disables_tracing_with_safe_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    status = configure_tracing(
        Settings(_env_file=None, langsmith_tracing=True, langsmith_api_key=None)
    )
    assert status.enabled is False
    assert "LANGSMITH_API_KEY is not set" in caplog.text
    assert ls_utils.tracing_is_enabled() is False


# 3. A synthetic operation generates a trace -------------------------------------------


def test_mcp_tool_call_generates_trace_with_safe_summary(
    recording_session: RecordingSession,
) -> None:
    result = asyncio.run(
        _mcp_service(FakeSDKClient()).call_tool(
            "get_patient_record", {"patient_id": SYNTHETIC_PATIENT_ID}
        )
    )

    # The application still receives the full, unredacted result.
    assert result["full_name"] == SYNTHETIC_NAME

    payloads = recording_session.run_payloads()
    names = {payload.get("name") for payload in payloads}
    assert "mcp.call_tool:get_patient_record" in names
    assert "mcp.list_tools" in names

    call_run = next(
        p for p in payloads
        if p.get("name") == "mcp.call_tool:get_patient_record" and "inputs" in p
    )
    assert call_run["run_type"] == "tool"
    assert call_run["session_name"] == "synthetic-test-project"
    assert call_run["inputs"] == {
        "tool_name": "get_patient_record",
        "argument_keys": ["patient_id"],
    }
    metadata = call_run["extra"]["metadata"]
    assert metadata["mcp_tool"] == "get_patient_record"
    assert metadata["service"] == "backend"

    uploaded = recording_session.uploaded_text()
    assert '"result_keys"' in uploaded
    _assert_no_sensitive_markers(uploaded)


# 4. Errors are visible in tracing -----------------------------------------------------


def test_mcp_tool_error_is_traced_with_sanitized_message(
    recording_session: RecordingSession,
) -> None:
    with pytest.raises(MCPToolExecutionError):
        asyncio.run(
            _mcp_service(FakeSDKClient(tool_error=True)).call_tool(
                "get_patient_record", {"patient_id": SYNTHETIC_PATIENT_ID}
            )
        )

    errors = [p["error"] for p in recording_session.run_payloads() if p.get("error")]
    assert errors == [
        "MCPToolExecutionError: MCP tool 'get_patient_record' reported an execution error."
    ]
    uploaded = recording_session.uploaded_text()
    assert "Traceback" not in uploaded
    assert '"error_type": "MCPToolExecutionError"' in uploaded.replace('":"', '": "')
    _assert_no_sensitive_markers(uploaded)


def test_unexpected_error_details_are_withheld_from_trace(
    recording_session: RecordingSession,
) -> None:
    with pytest.raises(ValueError):
        with traced_operation("synthetic.failure"):
            raise ValueError(f"unexpected failure for {SYNTHETIC_NAME}")

    errors = [p["error"] for p in recording_session.run_payloads() if p.get("error")]
    assert errors == ["ValueError: details withheld from trace."]
    _assert_no_sensitive_markers(recording_session.uploaded_text())


# 5. Sensitive values never reach trace payloads ---------------------------------------


def test_client_hooks_redact_payloads_from_any_traced_run(
    recording_session: RecordingSession,
) -> None:
    """Simulates a future LLM/LangGraph run that passes raw content to the tracer."""

    @langsmith.traceable(run_type="llm", name="synthetic.llm_call", metadata={
        "password": SYNTHETIC_PASSWORD, "ls_model_name": "synthetic-model"
    })
    def synthetic_llm_call(
        messages: list[dict[str, str]], patient_id: str, api_key: str
    ) -> dict[str, str]:
        return {"content": SYNTHETIC_NOTE, "contact": SYNTHETIC_EMAIL}

    synthetic_llm_call(
        [{"role": "user", "content": SYNTHETIC_NOTE}],
        SYNTHETIC_PATIENT_ID,
        SYNTHETIC_API_KEY,
    )

    payloads = recording_session.run_payloads()
    assert any(p.get("name") == "synthetic.llm_call" for p in payloads)
    created = next(p for p in payloads if "inputs" in p)
    assert created["inputs"]["messages"] == REDACTED_CLINICAL
    assert created["inputs"]["api_key"] == REDACTED_SECRET
    assert created["extra"]["metadata"]["ls_model_name"] == "synthetic-model"
    _assert_no_sensitive_markers(recording_session.uploaded_text())


def test_redaction_rules() -> None:
    redacted = redact_trace_payload(
        {
            "Authorization": "Bearer synthetic-token",
            "database_url": "postgresql+psycopg://user:pw@localhost/db",
            "transcript": "SYNTHETIC-NOTE-MARKER",
            "free_field": SYNTHETIC_NOTE,
            "lookup": f"id {SYNTHETIC_PATIENT_ID} mail {SYNTHETIC_EMAIL}",
            "reference": f"nhs {SYNTHETIC_NHS_NUMBER} dob {SYNTHETIC_DOB}",
            "large_number": 9990001234,
            "tool_name": "health_check",
            "argument_keys": ["patient_id"],
            "nested": [{"first_name": SYNTHETIC_NAME, "count": 2}],
        }
    )

    assert redacted["Authorization"] == REDACTED_SECRET
    assert redacted["database_url"] == REDACTED_SECRET
    assert redacted["transcript"] == REDACTED_CLINICAL
    assert redacted["free_field"].startswith("[REDACTED_TEXT length=")
    assert redacted["lookup"] == "id [REDACTED_ID] mail [REDACTED_EMAIL]"
    assert redacted["reference"] == "nhs [REDACTED_NUMBER] dob [REDACTED_DATE]"
    assert redacted["large_number"] == "[REDACTED_NUMBER]"
    assert redacted["tool_name"] == "health_check"
    assert redacted["argument_keys"] == ["patient_id"]
    assert redacted["nested"] == [{"first_name": REDACTED_CLINICAL, "count": 2}]
    assert redact_trace_payload(None) == {}
