"""Synthetic PostgreSQL tests for get_patient_record."""

from datetime import date, datetime, timezone
from uuid import UUID, uuid4

import pytest
from mcp import Client
from sqlalchemy import insert, select
from sqlalchemy.exc import OperationalError

from main import mcp
from services import patient_records
from tests.conftest import PatientTestDatabase


def _insert_patient(database: PatientTestDatabase) -> UUID:
    patient_id = uuid4()
    database.connection.execute(
        insert(database.tables["patients"]).values(
            id=patient_id,
            reference_code=f"SYNTHETIC-MCP-{uuid4().hex}",
            given_name="Fictional",
            family_name="Test Patient",
            date_of_birth=date(1988, 2, 3),
        )
    )
    return patient_id


def _insert_related_record(
    database: PatientTestDatabase,
    table_name: str,
    patient_id: UUID,
    **values: object,
) -> UUID:
    row_id = uuid4()
    database.connection.execute(
        insert(database.tables[table_name]).values(
            id=row_id,
            patient_id=patient_id,
            **values,
        )
    )
    return row_id


def _insert_clinician(database: PatientTestDatabase) -> UUID:
    clinician_id = uuid4()
    database.connection.execute(
        insert(database.tables["users"]).values(
            id=clinician_id,
            email=f"synthetic-{uuid4().hex}@example.test",
            display_name="Fictional Clinician",
        )
    )
    return clinician_id


def _insert_consultation(
    database: PatientTestDatabase, patient_id: UUID, clinician_id: UUID
) -> UUID:
    consultation_id = uuid4()
    database.connection.execute(
        insert(database.tables["consultations"]).values(
            id=consultation_id,
            patient_id=patient_id,
            clinician_id=clinician_id,
            started_at=datetime.now(timezone.utc),
            status="completed",
        )
    )
    return consultation_id


def _access(database: PatientTestDatabase, patient_id: UUID) -> tuple[str, str]:
    clinician_id = _insert_clinician(database)
    consultation_id = _insert_consultation(database, patient_id, clinician_id)
    return str(consultation_id), str(clinician_id)


async def _call_patient_record(
    patient_id: str,
    consultation_id: str | None = None,
    requesting_user_id: str | None = None,
):
    async with Client(mcp) as client:
        return await client.call_tool(
            "get_patient_record",
            {
                "patient_id": patient_id,
                "consultation_id": consultation_id or str(uuid4()),
                "requesting_user_id": requesting_user_id or str(uuid4()),
            },
        )


def _audit_rows(database: PatientTestDatabase, record_id: UUID) -> list[dict]:
    audit = database.tables["audit_events"]
    return [
        dict(row)
        for row in database.connection.execute(
            select(audit).where(audit.c.record_id == record_id)
        ).mappings()
    ]


@pytest.mark.anyio
async def test_existing_patient_returns_only_requested_current_record(
    patient_test_database: PatientTestDatabase,
) -> None:
    patient_id = _insert_patient(patient_test_database)
    _insert_related_record(
        patient_test_database,
        "medical_conditions",
        patient_id,
        name="Synthetic condition",
        status="active",
    )
    current_id = _insert_related_record(
        patient_test_database,
        "medications",
        patient_id,
        name="Synthetic current medication",
        status="current",
        dose="Synthetic dose",
        route="oral",
        frequency="Once daily",
        started_on=date(2025, 1, 1),
    )
    historical_id = _insert_related_record(
        patient_test_database,
        "medications",
        patient_id,
        name="Synthetic historical medication",
        status="historical",
    )
    _insert_related_record(
        patient_test_database,
        "allergies",
        patient_id,
        status="known_allergy",
        substance="Synthetic substance",
        reaction="Synthetic reaction",
        severity="mild",
    )

    result = await _call_patient_record(
        str(patient_id), *_access(patient_test_database, patient_id)
    )

    assert result.is_error is not True
    assert result.structured_content == {
        "patient": {
            "id": str(patient_id),
            "reference_code": next(
                row["reference_code"]
                for row in patient_test_database.connection.execute(
                    patient_test_database.tables["patients"].select().where(
                        patient_test_database.tables["patients"].c.id == patient_id
                    )
                ).mappings()
            ),
            "given_name": "Fictional",
            "family_name": "Test Patient",
            "date_of_birth": "1988-02-03",
        },
        "medical_conditions": {
            "information_status": "available",
            "items": [{"name": "Synthetic condition", "status": "active"}],
        },
        "current_medications": {
            "information_status": "available",
            "items": [
                {
                    "id": str(current_id),
                    "name": "Synthetic current medication",
                    "strength": None,
                    "dose": "Synthetic dose",
                    "route": "oral",
                    "frequency": "Once daily",
                    "duration": None,
                    "status": "current",
                    "started_on": "2025-01-01",
                    "ended_on": None,
                    "source_consultation_id": None,
                    "replaces_medication_id": None,
                    "ended_in_consultation_id": None,
                }
            ],
        },
        "allergies": {
            "information_status": "available",
            "items": [
                {
                    "status": "known_allergy",
                    "substance": "Synthetic substance",
                    "reaction": "Synthetic reaction",
                    "severity": "mild",
                }
            ],
        },
        # Historical medications are never current context, but are kept as history.
        "medication_history": {
            "information_status": "available",
            "items": [
                {
                    "id": str(historical_id),
                    "name": "Synthetic historical medication",
                    "strength": None,
                    "dose": None,
                    "route": None,
                    "frequency": None,
                    "duration": None,
                    "status": "historical",
                    "started_on": None,
                    "ended_on": None,
                    "source_consultation_id": None,
                    "replaces_medication_id": None,
                    "ended_in_consultation_id": None,
                }
            ],
        },
    }


@pytest.mark.anyio
async def test_unknown_patient_returns_clear_not_found_error(
    patient_test_database: PatientTestDatabase,
) -> None:
    del patient_test_database

    result = await _call_patient_record(str(uuid4()))

    assert result.is_error is True
    assert "Patient not found" in result.content[0].text


@pytest.mark.anyio
async def test_missing_conditions_are_reported_as_no_records(
    patient_test_database: PatientTestDatabase,
) -> None:
    patient_id = _insert_patient(patient_test_database)

    result = await _call_patient_record(
        str(patient_id), *_access(patient_test_database, patient_id)
    )

    assert result.structured_content["medical_conditions"] == {
        "information_status": "no_records",
        "items": [],
    }


@pytest.mark.anyio
async def test_missing_current_medications_are_not_reported_as_none(
    patient_test_database: PatientTestDatabase,
) -> None:
    patient_id = _insert_patient(patient_test_database)
    historical_id = _insert_related_record(
        patient_test_database,
        "medications",
        patient_id,
        name="Synthetic historical medication",
        status="historical",
    )

    result = await _call_patient_record(
        str(patient_id), *_access(patient_test_database, patient_id)
    )

    assert result.structured_content["current_medications"] == {
        "information_status": "no_current_records",
        "items": [],
    }


@pytest.mark.anyio
async def test_unknown_allergy_status_is_preserved(
    patient_test_database: PatientTestDatabase,
) -> None:
    patient_id = _insert_patient(patient_test_database)
    _insert_related_record(
        patient_test_database,
        "allergies",
        patient_id,
        status="unknown",
        substance=None,
        reaction=None,
        severity=None,
    )

    result = await _call_patient_record(
        str(patient_id), *_access(patient_test_database, patient_id)
    )

    assert result.structured_content["allergies"] == {
        "information_status": "available",
        "items": [
            {
                "status": "unknown",
                "substance": None,
                "reaction": None,
                "severity": None,
            }
        ],
    }
    assert "no_known_allergies" not in str(result.structured_content)


@pytest.mark.anyio
async def test_invalid_patient_id_is_rejected() -> None:
    result = await _call_patient_record("not-a-uuid")

    assert result.is_error is True
    assert "must be valid UUIDs" in result.content[0].text


@pytest.mark.anyio
async def test_database_error_is_sanitized(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_session_factory():
        raise OperationalError(
            "SELECT patient data",
            {"password": "SECRET_TEST_VALUE"},
            RuntimeError("SECRET_TEST_VALUE"),
        )

    monkeypatch.setattr(
        patient_records,
        "get_session_factory",
        fail_session_factory,
    )
    result = await _call_patient_record(str(uuid4()))

    assert result.is_error is True
    assert "temporarily unavailable" in result.content[0].text
    assert "SECRET_TEST_VALUE" not in result.content[0].text


@pytest.mark.anyio
async def test_unknown_status_medications_are_returned_not_hidden(
    patient_test_database: PatientTestDatabase,
) -> None:
    patient_id = _insert_patient(patient_test_database)
    _insert_related_record(
        patient_test_database,
        "medications",
        patient_id,
        name="Synthetic unknown-status medication",
        status="unknown",
    )

    result = await _call_patient_record(
        str(patient_id), *_access(patient_test_database, patient_id)
    )

    items = result.structured_content["current_medications"]["items"]
    assert [(item["name"], item["status"]) for item in items] == [
        ("Synthetic unknown-status medication", "unknown")
    ]


@pytest.mark.anyio
async def test_successful_read_is_audited_without_patient_details(
    patient_test_database: PatientTestDatabase,
) -> None:
    patient_id = _insert_patient(patient_test_database)
    consultation_id, clinician_id = _access(patient_test_database, patient_id)

    result = await _call_patient_record(str(patient_id), consultation_id, clinician_id)

    assert result.is_error is not True
    rows = _audit_rows(patient_test_database, patient_id)
    assert len(rows) == 1
    event = rows[0]
    assert event["action"] == "patient_record.read"
    assert event["outcome"] == "success"
    assert str(event["patient_id"]) == str(patient_id)
    assert str(event["consultation_id"]) == consultation_id
    assert event["actor_type"] == "service"
    assert event["actor_user_id"] is None
    assert event["details"] == {
        "workflow_stage": "patient_record_read",
        "auth_mode": "development",
    }
    serialized = str(event)
    assert "Fictional" not in serialized
    assert "1988" not in serialized


@pytest.mark.anyio
async def test_other_clinician_is_denied_and_denial_is_audited(
    patient_test_database: PatientTestDatabase,
) -> None:
    patient_id = _insert_patient(patient_test_database)
    consultation_id, _ = _access(patient_test_database, patient_id)
    other_clinician = _insert_clinician(patient_test_database)

    result = await _call_patient_record(
        str(patient_id), consultation_id, str(other_clinician)
    )

    assert result.is_error is True
    assert "access denied" in result.content[0].text
    assert "Fictional" not in result.content[0].text
    rows = _audit_rows(patient_test_database, patient_id)
    assert [(r["action"], r["outcome"]) for r in rows] == [
        ("patient_record.access_denied", "failure")
    ]
    assert rows[0]["details"] == {
        "workflow_stage": "patient_record_read",
        "detail_code": "access_denied",
        "auth_mode": "development",
    }


@pytest.mark.anyio
async def test_consultation_for_another_patient_is_denied(
    patient_test_database: PatientTestDatabase,
) -> None:
    patient_id = _insert_patient(patient_test_database)
    other_patient = _insert_patient(patient_test_database)
    consultation_id, clinician_id = _access(patient_test_database, other_patient)

    result = await _call_patient_record(str(patient_id), consultation_id, clinician_id)

    assert result.is_error is True
    assert "access denied" in result.content[0].text


@pytest.mark.anyio
async def test_patient_record_requires_consultation_and_requester() -> None:
    async with Client(mcp) as client:
        result = await client.call_tool(
            "get_patient_record", {"patient_id": str(uuid4())}
        )

    assert result.is_error is True
