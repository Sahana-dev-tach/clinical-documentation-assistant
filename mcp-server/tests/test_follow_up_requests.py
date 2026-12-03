"""Synthetic PostgreSQL tests for approval-gated follow-up requests."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
import os
from threading import Barrier
from typing import Any
from uuid import UUID, uuid4

import pytest
from mcp import Client
from sqlalchemy import MetaData, Table, create_engine, delete, func, insert, select
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from main import mcp
from services import follow_up_requests
from tests.conftest import PatientTestDatabase


def _insert_patient(database: PatientTestDatabase) -> UUID:
    patient_id = uuid4()
    database.connection.execute(
        insert(database.tables["patients"]).values(
            id=patient_id,
            reference_code=f"SYNTHETIC-FOLLOW-UP-{uuid4().hex}",
            given_name="Fictional",
            family_name="Follow-up Patient",
            date_of_birth=date(1991, 4, 7),
        )
    )
    return patient_id


def _insert_clinician(database: PatientTestDatabase) -> UUID:
    clinician_id = uuid4()
    database.connection.execute(
        insert(database.tables["users"]).values(
            id=clinician_id,
            email=f"follow-up-{uuid4().hex}@example.test",
            display_name="Fictional Follow-up Clinician",
        )
    )
    return clinician_id


def _insert_consultation(
    database: PatientTestDatabase,
    *,
    patient_id: UUID,
    clinician_id: UUID,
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


def _request_payload(
    *,
    patient_id: UUID,
    consultation_id: UUID,
    approval_id: UUID,
    **overrides: Any,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "patient_id": str(patient_id),
        "consultation_id": str(consultation_id),
        "follow_up_type": "routine review",
        "requested_interval_value": 3,
        "requested_interval_unit": "weeks",
        "clinical_reason": "Synthetic approved review reason.",
        "patient_response": "accepted",
        "approval_id": str(approval_id),
    }
    payload.update(overrides)
    return payload


def _insert_approval(
    database: PatientTestDatabase,
    *,
    patient_id: UUID,
    consultation_id: UUID,
    clinician_id: UUID,
    payload: dict[str, Any],
    purpose: str = "follow_up_request",
    decision: str = "approved",
) -> UUID:
    _, content_hash = follow_up_requests.serialize_follow_up_request(
        patient_id=patient_id,
        consultation_id=consultation_id,
        follow_up_type=payload["follow_up_type"],
        interval_value=payload["requested_interval_value"],
        interval_unit=payload["requested_interval_unit"],
        clinical_reason=payload["clinical_reason"],
        patient_response=payload["patient_response"],
    )
    approval_id = uuid4()
    database.connection.execute(
        insert(database.tables["approvals"]).values(
            id=approval_id,
            clinical_note_id=None,
            consultation_id=consultation_id,
            approved_content_hash=content_hash,
            approved_version=1 if purpose == "clinical_note" else None,
            purpose=purpose,
            follow_up_request_id=None,
            approving_user_id=clinician_id,
            decision=decision,
            consumed_at=None,
        )
    )
    return approval_id


def _create_approved_request(
    database: PatientTestDatabase,
    *,
    purpose: str = "follow_up_request",
    decision: str = "approved",
) -> tuple[UUID, UUID, UUID, UUID, dict[str, Any]]:
    patient_id = _insert_patient(database)
    clinician_id = _insert_clinician(database)
    consultation_id = _insert_consultation(
        database,
        patient_id=patient_id,
        clinician_id=clinician_id,
    )
    payload = _request_payload(
        patient_id=patient_id,
        consultation_id=consultation_id,
        approval_id=uuid4(),
    )
    approval_id = _insert_approval(
        database,
        patient_id=patient_id,
        consultation_id=consultation_id,
        clinician_id=clinician_id,
        payload=payload,
        purpose=purpose,
        decision=decision,
    )
    payload["approval_id"] = str(approval_id)
    return patient_id, clinician_id, consultation_id, approval_id, payload


async def _call_request(payload: dict[str, Any]):
    async with Client(mcp) as client:
        return await client.call_tool("create_follow_up_request", payload)


def _request_count(database: PatientTestDatabase) -> int:
    return database.connection.execute(
        select(func.count()).select_from(database.tables["follow_up_requests"])
    ).scalar_one()


@pytest.mark.anyio
async def test_valid_approval_creates_pending_scheduling_request(
    patient_test_database: PatientTestDatabase,
) -> None:
    _, _, consultation_id, approval_id, payload = _create_approved_request(
        patient_test_database
    )

    result = await _call_request(payload)

    assert result.is_error is not True
    assert result.structured_content["status"] == "pending_scheduling"
    assert result.structured_content["appointment_confirmed"] is False
    assert result.structured_content["requested_interval"] == {
        "value": 3,
        "unit": "weeks",
    }
    request_id = UUID(result.structured_content["request_id"])
    request = patient_test_database.connection.execute(
        select(patient_test_database.tables["follow_up_requests"]).where(
            patient_test_database.tables["follow_up_requests"].c.id == request_id
        )
    ).mappings().one()
    approval = patient_test_database.connection.execute(
        select(patient_test_database.tables["approvals"]).where(
            patient_test_database.tables["approvals"].c.id == approval_id
        )
    ).mappings().one()

    assert request["consultation_id"] == consultation_id
    assert request["requested_by_user_id"] == approval["approving_user_id"]
    assert request["follow_up_type"] == "routine review"
    assert request["description"] == "Synthetic approved review reason."
    assert request["patient_response"] == "accepted"
    assert request["status"] == "pending_scheduling"
    assert request["scheduled_for"] is None
    assert approval["follow_up_request_id"] == request_id
    assert approval["consumed_at"] is not None
    assert _request_count(patient_test_database) == 1
    events = patient_test_database.connection.execute(
        select(patient_test_database.tables["audit_events"]).where(
            patient_test_database.tables["audit_events"].c.record_id.in_(
                [approval_id, request_id]
            )
        )
    ).mappings().all()
    assert {event["action"] for event in events} == {
        "follow_up.approval_verified",
        "follow_up_request.created",
    }
    assert all(event["outcome"] == "success" for event in events)


@pytest.mark.anyio
async def test_missing_approval_is_rejected(
    patient_test_database: PatientTestDatabase,
) -> None:
    _, _, _, _, payload = _create_approved_request(
        patient_test_database
    )
    payload["approval_id"] = str(uuid4())

    result = await _call_request(payload)

    assert result.is_error is True
    assert "Approval not found" in result.content[0].text
    assert _request_count(patient_test_database) == 0
    failure_event = patient_test_database.connection.execute(
        select(patient_test_database.tables["audit_events"]).where(
            patient_test_database.tables["audit_events"].c.consultation_id
            == UUID(payload["consultation_id"]),
            patient_test_database.tables["audit_events"].c.action
            == "follow_up.approval_rejected"
        )
    ).mappings().one()
    assert failure_event["outcome"] == "failure"


@pytest.mark.anyio
async def test_rejected_approval_is_rejected(
    patient_test_database: PatientTestDatabase,
) -> None:
    _, _, _, _, payload = _create_approved_request(
        patient_test_database,
        decision="rejected",
    )

    result = await _call_request(payload)

    assert result.is_error is True
    assert "decision is not approved" in result.content[0].text
    assert _request_count(patient_test_database) == 0


@pytest.mark.anyio
async def test_clinical_note_approval_cannot_authorize_follow_up(
    patient_test_database: PatientTestDatabase,
) -> None:
    _, _, _, _, payload = _create_approved_request(
        patient_test_database,
        purpose="clinical_note",
    )

    result = await _call_request(payload)

    assert result.is_error is True
    assert "not for follow-up request creation" in result.content[0].text
    assert _request_count(patient_test_database) == 0


@pytest.mark.anyio
async def test_approval_for_another_patient_is_rejected(
    patient_test_database: PatientTestDatabase,
) -> None:
    _, _, _, _, payload = _create_approved_request(
        patient_test_database
    )
    other_patient_id = _insert_patient(patient_test_database)
    payload["patient_id"] = str(other_patient_id)

    result = await _call_request(payload)

    assert result.is_error is True
    assert "Consultation not found" in result.content[0].text
    assert _request_count(patient_test_database) == 0


@pytest.mark.anyio
async def test_approval_for_another_consultation_is_rejected(
    patient_test_database: PatientTestDatabase,
) -> None:
    patient_id, clinician_id, _, _, payload = _create_approved_request(
        patient_test_database
    )
    payload["consultation_id"] = str(
        _insert_consultation(
            patient_test_database,
            patient_id=patient_id,
            clinician_id=clinician_id,
        )
    )

    result = await _call_request(payload)

    assert result.is_error is True
    assert "does not belong" in result.content[0].text
    assert _request_count(patient_test_database) == 0


@pytest.mark.anyio
async def test_modified_follow_up_content_fails_hash_verification(
    patient_test_database: PatientTestDatabase,
) -> None:
    _, _, _, _, payload = _create_approved_request(patient_test_database)
    payload["clinical_reason"] = "Different synthetic reason."

    result = await _call_request(payload)

    assert result.is_error is True
    assert "does not match this follow-up request" in result.content[0].text
    assert _request_count(patient_test_database) == 0


@pytest.mark.anyio
async def test_reused_approval_cannot_create_duplicate_requests(
    patient_test_database: PatientTestDatabase,
) -> None:
    _, _, _, _, payload = _create_approved_request(patient_test_database)

    first = await _call_request(payload)
    second = await _call_request(payload)

    assert first.is_error is not True
    assert second.is_error is True
    assert "already been consumed" in second.content[0].text
    assert _request_count(patient_test_database) == 1


@pytest.mark.anyio
async def test_patient_declining_follow_up_creates_no_request(
    patient_test_database: PatientTestDatabase,
) -> None:
    _, _, _, approval_id, payload = _create_approved_request(
        patient_test_database
    )
    payload["patient_response"] = "declined"

    result = await _call_request(payload)

    assert result.is_error is True
    assert "requires explicit patient acceptance" in result.content[0].text
    assert _request_count(patient_test_database) == 0
    approval = patient_test_database.connection.execute(
        select(patient_test_database.tables["approvals"]).where(
            patient_test_database.tables["approvals"].c.id == approval_id
        )
    ).mappings().one()
    assert approval["follow_up_request_id"] is None
    assert approval["consumed_at"] is None
    consultation_id = UUID(payload["consultation_id"])
    assert patient_test_database.connection.execute(
        select(patient_test_database.tables["audit_events"]).where(
            patient_test_database.tables["audit_events"].c.consultation_id
            == consultation_id,
            patient_test_database.tables["audit_events"].c.action.in_(
                [
                    "follow_up.approval_verified",
                    "follow_up_request.created",
                ]
            ),
            patient_test_database.tables["audit_events"].c.outcome == "success",
        )
    ).all() == []


@pytest.mark.anyio
async def test_already_scheduled_follow_up_creates_no_duplicate(
    patient_test_database: PatientTestDatabase,
) -> None:
    _, clinician_id, consultation_id, approval_id, payload = (
        _create_approved_request(patient_test_database)
    )
    database = patient_test_database
    database.connection.execute(
        insert(database.tables["follow_up_requests"]).values(
            id=uuid4(),
            consultation_id=consultation_id,
            requested_by_user_id=clinician_id,
            description="Synthetic scheduled follow-up.",
            status="scheduled",
            scheduled_for=datetime.now(timezone.utc),
        )
    )

    result = await _call_request(payload)

    assert result.is_error is True
    assert "already scheduled" in result.content[0].text
    assert _request_count(database) == 1
    failure_event = database.connection.execute(
        select(database.tables["audit_events"]).where(
            database.tables["audit_events"].c.consultation_id == consultation_id,
            database.tables["audit_events"].c.action
            == "follow_up_request.already_scheduled"
        )
    ).mappings().one()
    assert failure_event["outcome"] == "failure"
    approval = database.connection.execute(
        select(database.tables["approvals"]).where(
            database.tables["approvals"].c.id == approval_id
        )
    ).mappings().one()
    assert approval["follow_up_request_id"] is None
    assert approval["consumed_at"] is None


@pytest.mark.anyio
async def test_invalid_ids_and_ambiguous_interval_are_rejected() -> None:
    invalid_id = await _call_request(
        {
            "patient_id": "invalid",
            "consultation_id": str(uuid4()),
            "follow_up_type": "routine review",
            "requested_interval_value": 3,
            "requested_interval_unit": "weeks",
            "clinical_reason": "Synthetic reason.",
            "patient_response": "accepted",
            "approval_id": str(uuid4()),
        }
    )
    ambiguous_interval = await _call_request(
        {
            "patient_id": str(uuid4()),
            "consultation_id": str(uuid4()),
            "follow_up_type": "routine review",
            "requested_interval_value": 3,
            "requested_interval_unit": "soon",
            "clinical_reason": "Synthetic reason.",
            "patient_response": "accepted",
            "approval_id": str(uuid4()),
        }
    )

    assert invalid_id.is_error is True
    assert "must be valid UUIDs" in invalid_id.content[0].text
    assert ambiguous_interval.is_error is True
    assert "must be days, weeks, months, or years" in (
        ambiguous_interval.content[0].text
    )


@pytest.mark.anyio
async def test_database_failure_rolls_back_request_and_approval(
    patient_test_database: PatientTestDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, _, _, approval_id, payload = _create_approved_request(
        patient_test_database
    )

    def fail_consuming_approval(*args: object, **kwargs: object) -> None:
        raise OperationalError(
            "UPDATE approvals",
            {"approval_id": str(approval_id)},
            RuntimeError("synthetic database failure"),
        )

    monkeypatch.setattr(
        follow_up_requests,
        "_consume_approval",
        fail_consuming_approval,
    )
    result = await _call_request(payload)

    assert result.is_error is True
    assert "temporarily unavailable" in result.content[0].text
    assert _request_count(patient_test_database) == 0
    approval = patient_test_database.connection.execute(
        select(patient_test_database.tables["approvals"]).where(
            patient_test_database.tables["approvals"].c.id == approval_id
        )
    ).mappings().one()
    assert approval["follow_up_request_id"] is None
    assert approval["consumed_at"] is None
    consultation_id = UUID(payload["consultation_id"])
    assert patient_test_database.connection.execute(
        select(patient_test_database.tables["audit_events"]).where(
            patient_test_database.tables["audit_events"].c.consultation_id
            == consultation_id,
            patient_test_database.tables["audit_events"].c.action.in_(
                [
                    "follow_up.approval_verified",
                    "follow_up_request.created",
                ]
            ),
            patient_test_database.tables["audit_events"].c.outcome == "success",
        )
    ).all() == []
    failure_event = patient_test_database.connection.execute(
        select(patient_test_database.tables["audit_events"]).where(
            patient_test_database.tables["audit_events"].c.consultation_id
            == consultation_id,
            patient_test_database.tables["audit_events"].c.action
            == "follow_up_request.creation_failed",
        )
    ).mappings().one()
    assert failure_event["details"]["detail_code"] == "database_error"


def test_concurrent_calls_cannot_consume_the_same_approval_twice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    test_url = os.getenv("TEST_DATABASE_URL")
    if not test_url:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL concurrency tests.")
    url = make_url(test_url)
    if (
        url.get_backend_name() != "postgresql"
        or url.get_driver_name() != "psycopg"
        or url.database is None
        or not url.database.endswith("_test")
    ):
        pytest.fail("Concurrency test requires a PostgreSQL *_test database.")

    application_url = os.getenv("DATABASE_URL")
    if application_url:
        application = make_url(application_url)
        if (url.host, url.port, url.database) == (
            application.host,
            application.port,
            application.database,
        ):
            pytest.fail("Concurrency test must not use the application database.")

    engine = create_engine(url, pool_pre_ping=True)
    patient_id = uuid4()
    clinician_id = uuid4()
    consultation_id = uuid4()
    approval_id = uuid4()
    metadata = MetaData()
    with engine.connect() as connection:
        tables = {
            name: Table(name, metadata, autoload_with=connection)
            for name in (
                "patients",
                "users",
                "consultations",
                "approvals",
                "follow_up_requests",
                "audit_events",
            )
        }

    payload = _request_payload(
        patient_id=patient_id,
        consultation_id=consultation_id,
        approval_id=approval_id,
    )
    _, content_hash = follow_up_requests.serialize_follow_up_request(
        patient_id=patient_id,
        consultation_id=consultation_id,
        follow_up_type=payload["follow_up_type"],
        interval_value=payload["requested_interval_value"],
        interval_unit=payload["requested_interval_unit"],
        clinical_reason=payload["clinical_reason"],
        patient_response=payload["patient_response"],
    )

    try:
        with engine.begin() as connection:
            connection.execute(
                insert(tables["patients"]).values(
                    id=patient_id,
                    reference_code=f"SYNTHETIC-CONCURRENT-{uuid4().hex}",
                    given_name="Fictional",
                    family_name="Concurrent Test",
                )
            )
            connection.execute(
                insert(tables["users"]).values(
                    id=clinician_id,
                    email=f"concurrent-{uuid4().hex}@example.test",
                    display_name="Fictional Concurrent Clinician",
                )
            )
            connection.execute(
                insert(tables["consultations"]).values(
                    id=consultation_id,
                    patient_id=patient_id,
                    clinician_id=clinician_id,
                    started_at=datetime.now(timezone.utc),
                    status="completed",
                )
            )
            connection.execute(
                insert(tables["approvals"]).values(
                    id=approval_id,
                    clinical_note_id=None,
                    consultation_id=consultation_id,
                    approved_content_hash=content_hash,
                    approved_version=None,
                    purpose="follow_up_request",
                    follow_up_request_id=None,
                    approving_user_id=clinician_id,
                    decision="approved",
                    consumed_at=None,
                )
            )

        barrier = Barrier(2)
        session_factory = sessionmaker(
            bind=engine,
            autoflush=False,
            expire_on_commit=False,
        )

        def synchronized_session_factory():
            barrier.wait(timeout=10)
            return session_factory

        monkeypatch.setattr(
            follow_up_requests,
            "get_session_factory",
            synchronized_session_factory,
        )

        def create_request() -> dict[str, Any]:
            return follow_up_requests.create_follow_up_request(
                patient_id=patient_id,
                consultation_id=consultation_id,
                follow_up_type=payload["follow_up_type"],
                interval_value=payload["requested_interval_value"],
                interval_unit=payload["requested_interval_unit"],
                clinical_reason=payload["clinical_reason"],
                patient_response=payload["patient_response"],
                approval_id=approval_id,
            )

        created = 0
        rejected = 0
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(create_request) for _ in range(2)]
            for future in futures:
                try:
                    future.result()
                    created += 1
                except follow_up_requests.FollowUpApprovalError:
                    rejected += 1

        with engine.connect() as connection:
            request_count = connection.execute(
                select(func.count())
                .select_from(tables["follow_up_requests"])
                .where(
                    tables["follow_up_requests"].c.consultation_id
                    == consultation_id
                )
            ).scalar_one()
            test_audit_events = connection.execute(
                select(func.count())
                .select_from(tables["audit_events"])
                .where(
                    tables["audit_events"].c.consultation_id == consultation_id
                )
            ).scalar_one()
        assert created == 1
        assert rejected == 1
        assert request_count == 1
        assert test_audit_events >= 2
    finally:
        with engine.begin() as connection:
            connection.execute(
                delete(tables["audit_events"]).where(
                    (tables["audit_events"].c.consultation_id == consultation_id)
                    | (tables["audit_events"].c.record_id == approval_id)
                )
            )
            connection.execute(
                delete(tables["approvals"]).where(
                    tables["approvals"].c.id == approval_id
                )
            )
            connection.execute(
                delete(tables["follow_up_requests"]).where(
                    tables["follow_up_requests"].c.consultation_id == consultation_id
                )
            )
            connection.execute(
                delete(tables["consultations"]).where(
                    tables["consultations"].c.id == consultation_id
                )
            )
            connection.execute(
                delete(tables["users"]).where(tables["users"].c.id == clinician_id)
            )
            connection.execute(
                delete(tables["patients"]).where(tables["patients"].c.id == patient_id)
            )
        engine.dispose()
