"""Tests for MCP server registration, behavior, and configuration."""

import pytest
from mcp import Client

from config.settings import SERVER_NAME, load_settings
from main import mcp


@pytest.mark.anyio
async def test_health_check_is_registered_and_returns_expected_result() -> None:
    async with Client(mcp, raise_exceptions=True) as client:
        tools = await client.list_tools()
        assert {tool.name for tool in tools.tools} == {
            "health_check",
            "get_patient_record",
            "save_clinical_note",
            "create_follow_up_request",
            "record_audit_event",
            "approve_clinical_note",
            "approve_follow_up_request",
            "approve_medication_changes",
            "save_medication_changes",
            "record_follow_up_not_needed",
        }

        result = await client.call_tool("health_check", {})

    assert result.is_error is not True
    assert result.structured_content == {
        "status": "ok",
        "server_name": SERVER_NAME,
        "message": "Clinical Documentation MCP Server is running.",
    }


@pytest.mark.anyio
async def test_unknown_tool_call_is_rejected() -> None:
    async with Client(mcp) as client:
        result = await client.call_tool("health_check_unknown", {})

    assert result.is_error is True


def test_settings_load_configurable_host_and_port(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCP_SERVER_HOST", "0.0.0.0")
    monkeypatch.setenv("MCP_SERVER_PORT", "8123")

    settings = load_settings()

    assert settings.host == "0.0.0.0"
    assert settings.port == 8123


def test_settings_default_to_mcp_port_8001(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MCP_SERVER_HOST", raising=False)
    monkeypatch.delenv("MCP_SERVER_PORT", raising=False)

    settings = load_settings()

    assert settings.host == "127.0.0.1"
    assert settings.port == 8001


@pytest.mark.parametrize("port", ["not-a-port", "0", "65536"])
def test_settings_reject_invalid_port(
    monkeypatch: pytest.MonkeyPatch,
    port: str,
) -> None:
    monkeypatch.setenv("MCP_SERVER_PORT", port)

    with pytest.raises(ValueError, match="MCP_SERVER_PORT"):
        load_settings()
