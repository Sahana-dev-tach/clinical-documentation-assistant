"""Tests for the API health endpoint and local configuration."""

import pytest
from fastapi.testclient import TestClient

from app.config.settings import Settings
from app.main import app

client = TestClient(app)


def test_health_endpoint_returns_status_and_message() -> None:
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "message": "Backend is running.",
    }


def test_health_endpoint_allows_local_vite_origin() -> None:
    response = client.options(
        "/api/health",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_settings_load_app_name_from_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_NAME", "Local Test App")

    settings = Settings(_env_file=None)

    assert settings.app_name == "Local Test App"
