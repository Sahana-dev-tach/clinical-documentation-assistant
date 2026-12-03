"""Runtime settings for the independent MCP server."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

SERVER_NAME = "Clinical Documentation MCP Server"
_BACKEND_ENV_FILE = Path(__file__).resolve().parents[2] / "backend" / ".env"


def load_environment() -> None:
    """Load local backend settings without overriding process environment values."""
    load_dotenv(_BACKEND_ENV_FILE, override=False)


load_environment()


@dataclass(frozen=True)
class Settings:
    """Network settings loaded from environment variables."""

    host: str = "127.0.0.1"
    port: int = 8001


def load_settings() -> Settings:
    """Load and validate MCP host and port settings from the environment."""
    load_environment()
    host = os.getenv("MCP_SERVER_HOST", "127.0.0.1").strip()
    if not host:
        raise ValueError("MCP_SERVER_HOST must not be empty.")

    raw_port = os.getenv("MCP_SERVER_PORT", "8001")
    try:
        port = int(raw_port)
    except ValueError as exc:
        raise ValueError("MCP_SERVER_PORT must be an integer.") from exc

    if not 1 <= port <= 65535:
        raise ValueError("MCP_SERVER_PORT must be between 1 and 65535.")

    return Settings(host=host, port=port)
