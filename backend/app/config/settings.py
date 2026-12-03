"""Backend settings loaded from environment variables or a local .env file."""

from typing import Literal
from uuid import UUID

from pydantic import AnyHttpUrl, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "AI Clinical Documentation Assistant"
    app_description: str = (
        "A development foundation for clinician-reviewed documentation assistance."
    )
    log_level: Literal["CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"] = "INFO"
    # "production" turns off the development identity and the development MCP
    # endpoints, and always marks the session cookie Secure (HTTPS only).
    app_env: Literal["development", "production"] = "development"
    # Sign-in sessions: signed out after this much inactivity, and after this long at most.
    session_idle_minutes: int = Field(default=30, ge=5, le=240)
    session_max_hours: int = Field(default=8, ge=1, le=24)
    # Secure cookies need HTTPS. Always on in production; optional for local http.
    session_cookie_secure: bool = False
    database_url: SecretStr | None = None
    test_database_url: SecretStr | None = None
    mcp_server_url: AnyHttpUrl | None = None
    mcp_client_timeout_seconds: float = Field(default=5.0, gt=0, le=60)
    mcp_dev_endpoints_enabled: bool = False
    # LangSmith tracing is opt-in. Payloads are redacted before upload; see
    # app/core/trace_redaction.py. Never place real patient data in traced runs.
    langsmith_tracing: bool = False
    langsmith_api_key: SecretStr | None = None
    langsmith_project: str = Field(
        default="clinical-documentation-assistant-dev",
        min_length=1,
    )
    langsmith_endpoint: AnyHttpUrl | None = None
    # OpenAI draft-note generation. Both the key and the model must be set; otherwise the
    # note workflow stops with "generation_not_configured". Use synthetic data only:
    # never send real patient data to OpenAI.
    openai_api_key: SecretStr | None = None
    openai_model: str | None = None
    openai_timeout_seconds: float = Field(default=60.0, gt=0, le=300)
    openai_max_output_tokens: int = Field(default=4000, ge=256, le=32000)
    # Only sent when set; some models do not accept a temperature.
    openai_temperature: float | None = Field(default=None, ge=0, le=2)
    # SDK retries for timeouts, rate limits and server errors. Off by default so one
    # workflow run makes at most one generation request.
    openai_max_retries: int = Field(default=0, ge=0, le=2)
    # Where paused LangGraph workflows are checkpointed. "memory" loses them on restart;
    # "postgres" stores them in DATABASE_URL (schema "langgraph") so they can be resumed.
    # Checkpoints contain consultation text and drafts: synthetic data only.
    workflow_checkpointer: Literal["memory", "postgres"] = "memory"
    # DEVELOPMENT-ONLY clinician identity. This is NOT authentication: every request
    # acts as this user. Real authentication and authorisation are required before any
    # real patient data is used.
    dev_clinician_identity_enabled: bool = False
    dev_clinician_user_id: UUID | None = None
    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )
