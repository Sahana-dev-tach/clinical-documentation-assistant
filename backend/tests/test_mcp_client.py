"""Unit tests for the FastAPI MCP client service."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import httpx2
import pytest

from app.mcp_client import client as mcp_client_module
from app.config.settings import Settings
from app.mcp_client.client import (
    MCPClientService,
    MCPConnectionError,
    MCPInvalidArgumentsError,
    MCPRequestTimeoutError,
    MCPToolExecutionError,
    MCPUnexpectedResponseError,
    MCPUnknownToolError,
)


def _tool(name: str, input_schema: dict[str, Any]) -> SimpleNamespace:
    return SimpleNamespace(
        name=name,
        description=f"Synthetic {name} tool.",
        input_schema=input_schema,
    )


_TOOLS = [
    _tool("health_check", {"type": "object", "properties": {}}),
    _tool(
        "get_patient_record",
        {
            "type": "object",
            "properties": {"patient_id": {"type": "string"}},
            "required": ["patient_id"],
        },
    ),
    _tool("save_clinical_note", {"type": "object", "properties": {}}),
    _tool("create_follow_up_request", {"type": "object", "properties": {}}),
    _tool("record_audit_event", {"type": "object", "properties": {}}),
]


class FakeClient:
    def __init__(
        self,
        server_url: str,
        *,
        read_timeout_seconds: float,
    ) -> None:
        self.server_url = server_url
        self.read_timeout_seconds = read_timeout_seconds
        self.entered = False
        self.exited = False
        self.calls: list[tuple[str, dict[str, Any] | None]] = []
        self.result: SimpleNamespace = SimpleNamespace(
            is_error=False,
            structured_content={"status": "ok"},
        )

    async def __aenter__(self) -> FakeClient:
        self.entered = True
        return self

    async def __aexit__(
        self,
        _exc_type: object,
        _exc_val: object,
        _exc_tb: object,
    ) -> None:
        del _exc_type, _exc_val, _exc_tb
        self.exited = True

    async def list_tools(self) -> SimpleNamespace:
        return SimpleNamespace(tools=_TOOLS)

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any] | None,
    ) -> SimpleNamespace:
        self.calls.append((name, arguments))
        return self.result


def _patch_client(
    monkeypatch: pytest.MonkeyPatch,
    client_factory: Any | None = None,
) -> list[FakeClient]:
    clients: list[FakeClient] = []

    def create_client(
        server_url: str,
        *,
        read_timeout_seconds: float,
    ) -> FakeClient:
        if client_factory is None:
            client = FakeClient(
                server_url,
                read_timeout_seconds=read_timeout_seconds,
            )
        else:
            client = client_factory(
                server_url,
                read_timeout_seconds=read_timeout_seconds,
            )
        clients.append(client)
        return client

    monkeypatch.setattr(mcp_client_module, "Client", create_client)
    return clients


def test_mcp_settings_load_url_timeout_and_dev_flag(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MCP_SERVER_URL", "http://127.0.0.1:8001/mcp")
    monkeypatch.setenv("MCP_CLIENT_TIMEOUT_SECONDS", "3.5")
    monkeypatch.setenv("MCP_DEV_ENDPOINTS_ENABLED", "true")

    settings = Settings(_env_file=None)

    assert str(settings.mcp_server_url) == "http://127.0.0.1:8001/mcp"
    assert settings.mcp_client_timeout_seconds == 3.5
    assert settings.mcp_dev_endpoints_enabled is True


@pytest.mark.anyio
async def test_connects_and_discovers_all_registered_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clients = _patch_client(monkeypatch)
    service = MCPClientService(
        "http://127.0.0.1:8001/mcp",
        timeout_seconds=1,
    )

    await service.start()

    tools = await service.list_tools()
    assert [tool["name"] for tool in tools] == [
        "health_check",
        "get_patient_record",
        "save_clinical_note",
        "create_follow_up_request",
        "record_audit_event",
    ]
    assert clients[0].entered is True
    await service.close()


@pytest.mark.anyio
async def test_health_check_returns_structured_tool_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clients = _patch_client(monkeypatch)
    service = MCPClientService("http://127.0.0.1:8001/mcp")
    await service.start()

    result = await service.call_tool("health_check", {})

    assert result == {"status": "ok"}
    assert clients[0].calls == [("health_check", {})]
    await service.close()


@pytest.mark.anyio
async def test_synthetic_patient_record_is_returned_as_structured_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    patient_id = "11111111-2222-4333-8444-555555555555"
    patient_result = {
        "patient": {
            "id": patient_id,
            "reference_code": "SYNTHETIC-MCP-CLIENT",
            "given_name": "Fictional",
            "family_name": "Test Patient",
            "date_of_birth": "2000-01-02",
        },
        "medical_conditions": {"information_status": "no_records", "items": []},
        "current_medications": {
            "information_status": "no_current_records",
            "items": [],
        },
        "allergies": {"information_status": "no_records", "items": []},
    }

    def create_client(
        server_url: str,
        *,
        read_timeout_seconds: float,
    ) -> FakeClient:
        client = FakeClient(
            server_url,
            read_timeout_seconds=read_timeout_seconds,
        )
        client.result.structured_content = patient_result
        return client

    clients = _patch_client(monkeypatch, create_client)
    service = MCPClientService("http://127.0.0.1:8001/mcp")
    await service.start()

    result = await service.call_tool(
        "get_patient_record",
        {"patient_id": patient_id},
    )

    assert result == patient_result
    assert clients[0].calls == [
        ("get_patient_record", {"patient_id": patient_id})
    ]
    await service.close()


@pytest.mark.anyio
async def test_unavailable_mcp_server_does_not_prevent_service_startup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unavailable_client(
        server_url: str,
        *,
        read_timeout_seconds: float,
    ) -> FakeClient:
        class UnavailableClient(FakeClient):
            async def __aenter__(self) -> FakeClient:
                raise ExceptionGroup(
                    "synthetic transport failure",
                    [httpx2.ConnectError("synthetic connection failure")],
                )

        return UnavailableClient(
            server_url,
            read_timeout_seconds=read_timeout_seconds,
        )

    _patch_client(monkeypatch, unavailable_client)
    service = MCPClientService("http://127.0.0.1:8001/mcp", timeout_seconds=0.1)

    await service.start()

    with pytest.raises(MCPConnectionError):
        await service.list_tools()


@pytest.mark.anyio
async def test_connection_timeout_is_reported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def slow_client(
        server_url: str,
        *,
        read_timeout_seconds: float,
    ) -> FakeClient:
        class SlowClient(FakeClient):
            async def __aenter__(self) -> FakeClient:
                await asyncio.Event().wait()
                return self

        return SlowClient(
            server_url,
            read_timeout_seconds=read_timeout_seconds,
        )

    _patch_client(monkeypatch, slow_client)
    service = MCPClientService("http://127.0.0.1:8001/mcp", timeout_seconds=0.01)

    with pytest.raises(MCPRequestTimeoutError):
        await service.list_tools()


@pytest.mark.anyio
async def test_unknown_tool_is_rejected_without_calling_server(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clients = _patch_client(monkeypatch)
    service = MCPClientService("http://127.0.0.1:8001/mcp")
    await service.start()

    with pytest.raises(MCPUnknownToolError):
        await service.call_tool("not_registered", {})

    assert clients[0].calls == []
    await service.close()


@pytest.mark.anyio
async def test_invalid_arguments_are_rejected_before_tool_execution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clients = _patch_client(monkeypatch)
    service = MCPClientService("http://127.0.0.1:8001/mcp")
    await service.start()

    with pytest.raises(MCPInvalidArgumentsError):
        await service.call_tool("health_check", {"unexpected": True})

    assert clients[0].calls == []
    await service.close()


@pytest.mark.anyio
async def test_tool_error_and_unstructured_result_are_reported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clients = _patch_client(monkeypatch)
    service = MCPClientService("http://127.0.0.1:8001/mcp")
    await service.start()

    clients[0].result.is_error = True
    with pytest.raises(MCPToolExecutionError):
        await service.call_tool("health_check", {})

    clients[0].result.is_error = False
    clients[0].result.structured_content = None
    with pytest.raises(MCPUnexpectedResponseError):
        await service.call_tool("health_check", {})

    await service.close()


@pytest.mark.anyio
async def test_connection_termination_is_reported_and_next_call_reconnects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def create_client(
        server_url: str,
        *,
        read_timeout_seconds: float,
    ) -> FakeClient:
        if not clients:
            class TerminatedClient(FakeClient):
                async def call_tool(
                    self,
                    name: str,
                    arguments: dict[str, Any] | None,
                ) -> SimpleNamespace:
                    del name, arguments
                    raise httpx2.ConnectError("synthetic disconnected transport")

            return TerminatedClient(
                server_url,
                read_timeout_seconds=read_timeout_seconds,
            )
        return FakeClient(
            server_url,
            read_timeout_seconds=read_timeout_seconds,
        )

    clients = _patch_client(monkeypatch, create_client)
    service = MCPClientService("http://127.0.0.1:8001/mcp")
    await service.start()

    with pytest.raises(MCPConnectionError):
        await service.call_tool("health_check", {})
    assert clients[0].exited is True

    assert await service.call_tool("health_check", {}) == {"status": "ok"}
    assert len(clients) == 2
    await service.close()


@pytest.mark.anyio
async def test_client_resources_are_closed_on_shutdown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clients = _patch_client(monkeypatch)
    service = MCPClientService("http://127.0.0.1:8001/mcp")

    await service.start()
    await service.close()

    assert clients[0].exited is True


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
