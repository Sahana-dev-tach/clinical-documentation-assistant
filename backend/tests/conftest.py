"""Fixtures for isolated PostgreSQL integration tests."""

import os

# Process environment overrides the local .env file, so the test suite never sends
# traces to LangSmith even when a developer has enabled tracing locally.
os.environ["LANGSMITH_TRACING"] = "false"
# Tests set the development clinician identity explicitly where needed.
os.environ["DEV_CLINICIAN_IDENTITY_ENABLED"] = "false"
# Tests never call OpenAI: a fake key replaces any real key from .env, and the SDK is
# pointed at a closed local port, so even an unmocked call cannot leave the machine.
os.environ["OPENAI_API_KEY"] = "test-key-not-real"
os.environ["OPENAI_BASE_URL"] = "http://127.0.0.1:9/v1"
# Tests use the in-memory checkpointer unless a test opts in to PostgreSQL explicitly.
os.environ["WORKFLOW_CHECKPOINTER"] = "memory"

from collections.abc import Generator

import pytest
from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.config.settings import Settings
from app.database.base import Base
from app.database.connection import check_database_connection, create_session_factory
import app.models  # noqa: F401 - register every mapped model
from app.workflows.note.nodes import generate_note as generate_note_node
from tests.mock_note_generator import generate_draft as mock_generate_draft


@pytest.fixture(autouse=True)
def offline_note_generator(monkeypatch: pytest.MonkeyPatch) -> None:
    """Workflow tests use the deterministic mock generator instead of OpenAI."""

    async def generate(segments, facts, settings=None):
        return mock_generate_draft(segments, facts)

    monkeypatch.setattr(generate_note_node, "generate_note_draft", generate)


@pytest.fixture(scope="session")
def database_engine() -> Generator[Engine, None, None]:
    """Use only the explicitly configured PostgreSQL test database."""
    settings = Settings()
    test_url = settings.test_database_url
    if test_url is None:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL integration tests.")

    url = make_url(test_url.get_secret_value())
    if (
        url.get_backend_name() != "postgresql"
        or url.get_driver_name() != "psycopg"
    ):
        pytest.fail("TEST_DATABASE_URL must use PostgreSQL with psycopg 3.")
    if url.database is None or not url.database.endswith("_test"):
        pytest.fail("TEST_DATABASE_URL must name a separate *_test database.")

    if settings.database_url is not None:
        application_url = make_url(settings.database_url.get_secret_value())
        if (
            url.host,
            url.port,
            url.database,
        ) == (
            application_url.host,
            application_url.port,
            application_url.database,
        ):
            pytest.fail("TEST_DATABASE_URL must not point at DATABASE_URL.")

    engine = create_engine(test_url.get_secret_value(), pool_pre_ping=True)
    check_database_connection(engine)
    Base.metadata.create_all(engine)

    yield engine
    engine.dispose()


@pytest.fixture
def db_session(database_engine: Engine) -> Generator[Session, None, None]:
    """Yield a session and roll back test changes afterward."""
    session_factory = create_session_factory(database_engine)
    session = session_factory()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
