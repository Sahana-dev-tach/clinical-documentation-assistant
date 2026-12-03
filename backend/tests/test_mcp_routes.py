"""Tests for the controlled FastAPI MCP development endpoints and lifespan."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient
import pytest

from app.api.mcp_routes import get_mcp_client
from app import main as main_module
from app.main import app
from app.mcp_client.client import MCPConnectionError


class StubMCPClient:
    async def list_tools(self) -> list[dict[str, str | None]]:
        return [
            {"name": "health_check", "description": "Synthetic health tool."},
            {"name": "get_patient_record", "description": "Synthetic read tool."},
        ]

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, object],
    ) -> dict[str, object]:
        assert name == "health_check"
        assert arguments == {}
        return {"status": "ok", "server_name": "Synthetic MCP Server"}


def test_dev_mcp_endpoints_are_gated_and_call_only_health_check() -> None:
    previous_state = getattr(app.state, "mcp_dev_endpoints_enabled", False)
    app.dependency_overrides[get_mcp_client] = StubMCPClient
    try:
        with TestClient(app) as test_client:
            app.state.mcp_dev_endpoints_enabled = False
            disabled = test_client.get("/api/dev/mcp/status")
            assert disabled.status_code == 404

            app.state.mcp_dev_endpoints_enabled = True
            status = test_client.get("/api/dev/mcp/status")
            tools = test_client.get("/api/dev/mcp/tools")
            health = test_client.post("/api/dev/mcp/health-check")
            unrestricted = test_client.post(
                "/api/dev/mcp/call",
                json={"name": "save_clinical_note", "arguments": {}},
            )

        assert status.status_code == 200
        assert status.json() == {"status": "connected", "tool_count": 2}
        assert tools.status_code == 200
        assert [tool["name"] for tool in tools.json()["tools"]] == [
            "health_check",
            "get_patient_record",
        ]
        assert health.status_code == 200
        assert health.json()["status"] == "ok"
        assert unrestricted.status_code == 404
    finally:
        app.dependency_overrides.pop(get_mcp_client, None)
        app.state.mcp_dev_endpoints_enabled = previous_state


def test_unavailable_mcp_server_maps_to_safe_service_unavailable() -> None:
    class UnavailableMCPClient:
        async def list_tools(self) -> list[dict[str, str | None]]:
            raise MCPConnectionError("synthetic transport detail")

    previous_state = getattr(app.state, "mcp_dev_endpoints_enabled", False)
    app.dependency_overrides[get_mcp_client] = lambda: UnavailableMCPClient()
    try:
        with TestClient(app) as test_client:
            app.state.mcp_dev_endpoints_enabled = True
            response = test_client.get("/api/dev/mcp/status")
    finally:
        app.dependency_overrides.pop(get_mcp_client, None)
        app.state.mcp_dev_endpoints_enabled = previous_state

    assert response.status_code == 503
    assert response.json() == {"detail": "MCP server is unavailable."}


@pytest.mark.anyio
async def test_fastapi_lifespan_starts_and_closes_mcp_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_client = SimpleNamespace(start=AsyncMock(), close=AsyncMock())

    def create_client(*args: object, **kwargs: object) -> SimpleNamespace:
        del args, kwargs
        return fake_client

    monkeypatch.setattr(
        main_module,
        "MCPClientService",
        create_client,
    )

    async with app.router.lifespan_context(app):
        assert app.state.mcp_client is fake_client
        fake_client.start.assert_awaited_once()
        fake_client.close.assert_not_awaited()

    fake_client.close.assert_awaited_once()


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
