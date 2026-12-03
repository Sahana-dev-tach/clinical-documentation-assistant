"""FastAPI application entry point."""

import logging
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.auth_routes import router as auth_router
from app.api.clinical_routes import router as clinical_router
from app.api.consultation_routes import router as consultation_router
from app.api.follow_up_routes import router as follow_up_router
from app.api.mcp_routes import router as mcp_router
from app.api.routes import router
from app.api.workflow_routes import router as workflow_router
from app.config.logging_config import configure_logging
from app.config.settings import Settings
from app.core.dev_identity import build_dev_clinician
from app.core.tracing import configure_tracing, shutdown_tracing
from app.mcp_client import MCPClientService
from app.workflows import runner
from app.workflows.checkpointer import CHECKPOINT_SCHEMA, open_postgres_checkpointer

settings = Settings()
configure_logging(settings.log_level)
logger = logging.getLogger(__name__)


def _use_postgres_checkpointer():
    """Store workflow checkpoints in PostgreSQL. Fails startup rather than silently
    falling back to memory, so a configured restart-safe setup is never lost."""
    if settings.database_url is None:
        raise RuntimeError("WORKFLOW_CHECKPOINTER=postgres requires DATABASE_URL.")
    saver, pool = open_postgres_checkpointer(settings.database_url.get_secret_value())
    runner.use_checkpointer(saver)
    logger.info("Workflow checkpoints are stored in PostgreSQL schema '%s'.", CHECKPOINT_SCHEMA)
    return pool


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncGenerator[None, None]:
    """Own the MCP client for the application lifespan without blocking API startup."""
    tracing_status = configure_tracing(settings)
    application.state.tracing_enabled = tracing_status.enabled
    application.state.settings = settings
    application.state.clinician_identity = build_dev_clinician(settings)
    client = MCPClientService(
        str(settings.mcp_server_url) if settings.mcp_server_url else None,
        timeout_seconds=settings.mcp_client_timeout_seconds,
    )
    application.state.mcp_client = client
    # Development MCP endpoints are never available in production.
    application.state.mcp_dev_endpoints_enabled = (
        settings.mcp_dev_endpoints_enabled and settings.app_env != "production"
    )
    checkpoint_pool = (
        _use_postgres_checkpointer() if settings.workflow_checkpointer == "postgres" else None
    )
    await client.start()
    try:
        yield
    finally:
        await client.close()
        if checkpoint_pool is not None:
            checkpoint_pool.close()
        shutdown_tracing(tracing_status)


app = FastAPI(
    title=settings.app_name,
    description=settings.app_description,
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,  # explicit origins: required with cookies
    allow_credentials=True,  # lets the browser send the HttpOnly session cookie
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router, prefix="/api")
app.include_router(auth_router, prefix="/api")
app.include_router(mcp_router, prefix="/api")
app.include_router(consultation_router, prefix="/api")
app.include_router(follow_up_router, prefix="/api")
app.include_router(clinical_router, prefix="/api")
app.include_router(workflow_router, prefix="/api")

logger.info("Application initialized")
