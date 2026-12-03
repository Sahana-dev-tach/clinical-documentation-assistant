"""LangSmith tracing configuration and privacy-preserving trace helpers.

Tracing uses the official LangSmith SDK global configuration (``langsmith.configure``)
so that manual traces here, and any future LangChain/LangGraph runs, share one client
whose ``hide_inputs``/``hide_outputs``/``hide_metadata`` hooks redact every payload.
"""

import logging
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import langsmith
from langsmith import Client
from langsmith.run_trees import RunTree

from app.config.settings import Settings
from app.core.trace_redaction import redact_text, redact_trace_payload

logger = logging.getLogger(__name__)

TRACE_TAGS = ["clinical-documentation-assistant", "backend"]
TRACE_METADATA = {"service": "backend", "trace_policy": "redacted-summaries-only"}


@dataclass(frozen=True)
class TracingStatus:
    """Outcome of tracing configuration, safe to log (never contains secrets)."""

    enabled: bool
    project_name: str | None
    reason: str


def build_langsmith_client(settings: Settings, **client_options: Any) -> Client:
    """Create a LangSmith client whose hooks redact every run payload.

    ``client_options`` exists for tests (for example an offline HTTP session); the
    redaction hooks cannot be overridden through it.
    """
    if settings.langsmith_api_key is None:
        raise ValueError("LANGSMITH_API_KEY is required to build a LangSmith client.")
    return Client(
        **client_options,
        api_key=settings.langsmith_api_key.get_secret_value(),
        api_url=str(settings.langsmith_endpoint).rstrip("/")
        if settings.langsmith_endpoint
        else None,
        hide_inputs=redact_trace_payload,
        hide_outputs=redact_trace_payload,
        hide_metadata=redact_trace_payload,
        omit_traced_runtime_info=True,
    )


def configure_tracing(
    settings: Settings,
    *,
    client: Client | None = None,
) -> TracingStatus:
    """Enable or explicitly disable LangSmith tracing from application settings.

    Disabling is explicit (``enabled=False``) so stray ``LANGSMITH_TRACING`` process
    environment variables cannot enable tracing without the redacting client.
    """
    if not settings.langsmith_tracing:
        langsmith.configure(enabled=False)
        return TracingStatus(False, None, "LANGSMITH_TRACING is disabled.")

    if client is None and settings.langsmith_api_key is None:
        langsmith.configure(enabled=False)
        logger.warning(
            "LangSmith tracing was requested but LANGSMITH_API_KEY is not set; "
            "tracing is disabled."
        )
        return TracingStatus(False, None, "LANGSMITH_API_KEY is not set.")

    langsmith.configure(
        client=client or build_langsmith_client(settings),
        enabled=True,
        project_name=settings.langsmith_project,
        tags=list(TRACE_TAGS),
        metadata=dict(TRACE_METADATA),
    )
    logger.info(
        "LangSmith tracing enabled for project '%s'.", settings.langsmith_project
    )
    return TracingStatus(True, settings.langsmith_project, "Tracing enabled.")


def shutdown_tracing(status: TracingStatus) -> None:
    """Flush buffered runs so traces are not lost when the process stops."""
    if not status.enabled:
        return
    try:
        from langsmith.run_trees import get_cached_client

        get_cached_client().flush()
    except Exception:  # noqa: BLE001 - tracing must never break shutdown
        logger.warning("LangSmith traces could not be flushed during shutdown.")


def safe_error_summary(error: BaseException) -> str:
    """Describe an error for trace data without stack frames or payload values."""
    from app.mcp_client.client import MCPClientError

    if isinstance(error, MCPClientError):
        return f"{type(error).__name__}: {redact_text(str(error))}"
    return f"{type(error).__name__}: details withheld from trace."


@contextmanager
def traced_operation(
    name: str,
    *,
    run_type: str = "chain",
    inputs: Mapping[str, Any] | None = None,
    metadata: Mapping[str, Any] | None = None,
    tags: list[str] | None = None,
) -> Iterator[RunTree]:
    """Trace one operation with pre-summarized inputs and a sanitized error.

    The SDK's default error capture includes ``repr(exc)`` and a stack trace, which do
    not pass through the redaction hooks, so this records a sanitized error instead.
    When tracing is disabled the SDK returns an unposted run and nothing is sent.
    """
    with langsmith.trace(
        name,
        run_type=run_type,  # type: ignore[arg-type]
        inputs=dict(inputs or {}),
        metadata=dict(metadata or {}),
        tags=tags,
        exceptions_to_handle=(Exception,),
    ) as run:
        try:
            yield run
        except Exception as exc:
            run.add_metadata({"error_type": type(exc).__name__})
            run.end(error=safe_error_summary(exc))
            raise
