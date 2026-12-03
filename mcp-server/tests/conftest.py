"""Fixtures for isolated PostgreSQL MCP integration tests."""

import os
from collections.abc import Generator
from dataclasses import dataclass

import pytest
from sqlalchemy import Connection, MetaData, Table, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from services import (
    approvals,
    follow_up_decisions,
    audit_events,
    clinical_notes,
    follow_up_requests,
    medication_changes,
    patient_records,
)
from tools import audit_events as audit_event_tools


@dataclass
class PatientTestDatabase:
    """Test connection and reflected tables from the existing migrated schema."""

    connection: Connection
    tables: dict[str, Table]


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def patient_test_database(
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[PatientTestDatabase, None, None]:
    """Use only the configured *_test database and roll back every synthetic row."""
    test_url = os.getenv("TEST_DATABASE_URL")
    if not test_url:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL patient-record tests.")

    url = make_url(test_url)
    if (
        url.get_backend_name() != "postgresql"
        or url.get_driver_name() != "psycopg"
    ):
        pytest.fail("TEST_DATABASE_URL must use PostgreSQL with psycopg 3.")
    if url.database is None or not url.database.endswith("_test"):
        pytest.fail("TEST_DATABASE_URL must name a separate *_test database.")

    application_url = os.getenv("DATABASE_URL")
    if application_url:
        application = make_url(application_url)
        if (url.host, url.port, url.database) == (
            application.host,
            application.port,
            application.database,
        ):
            pytest.fail("Patient-record tests must not use the application database.")

    engine = create_engine(url, pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            try:
                connection.execute(text("SELECT 1"))
            except SQLAlchemyError:
                pytest.fail("Could not connect to TEST_DATABASE_URL.")

            metadata = MetaData()
            table_names = (
                "patients",
                "medical_conditions",
                "medications",
                "allergies",
                "users",
                "consultations",
                "clinical_notes",
                "approvals",
                "follow_up_requests",
                "audit_events",
            )
            tables = {
                name: Table(name, metadata, autoload_with=connection)
                for name in table_names
            }
            if connection.in_transaction():
                connection.rollback()

            transaction = connection.begin()
            session_factory = sessionmaker(
                bind=connection,
                autoflush=False,
                expire_on_commit=False,
                join_transaction_mode="create_savepoint",
            )
            monkeypatch.setattr(
                patient_records,
                "get_session_factory",
                lambda: session_factory,
            )
            monkeypatch.setattr(
                clinical_notes,
                "get_session_factory",
                lambda: session_factory,
            )
            monkeypatch.setattr(
                follow_up_requests,
                "get_session_factory",
                lambda: session_factory,
            )
            monkeypatch.setattr(
                medication_changes,
                "get_session_factory",
                lambda: session_factory,
            )
            monkeypatch.setattr(
                approvals,
                "get_session_factory",
                lambda: session_factory,
            )
            monkeypatch.setattr(
                follow_up_decisions,
                "get_session_factory",
                lambda: session_factory,
            )
            monkeypatch.setattr(
                audit_events,
                "get_session_factory",
                lambda: session_factory,
            )
            monkeypatch.setattr(
                audit_event_tools,
                "get_session_factory",
                lambda: session_factory,
            )
            try:
                yield PatientTestDatabase(connection=connection, tables=tables)
            finally:
                transaction.rollback()
    finally:
        engine.dispose()
