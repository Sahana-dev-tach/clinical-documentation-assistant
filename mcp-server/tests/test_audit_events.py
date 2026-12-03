"""Synthetic PostgreSQL tests for validated, append-only audit events."""

from uuid import UUID, uuid4

import pytest
from mcp import Client
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from main import mcp
from tools import audit_events as audit_event_tools
from tests.conftest import PatientTestDatabase


def _event_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "action": "mcp.tool_invoked",
        "record_type": "mcp_tool",
        "record_id": str(uuid4()),
        "outcome": "success",
        "details": {
            "workflow_stage": "manual_event",
            "tool_name": "health_check",
        },
    }
    payload.update(overrides)
    return payload


async def _call_record_event(payload: dict[str, object]):
    async with Client(mcp) as client:
        return await client.call_tool("record_audit_event", payload)


@pytest.mark.anyio
async def test_valid_event_is_created_with_fixed_service_identity(
    patient_test_database: PatientTestDatabase,
) -> None:
    correlation_id = uuid4()
    result = await _call_record_event(
        _event_payload(correlation_id=str(correlation_id))
    )

    assert result.is_error is not True
    response = result.structured_content
    assert response["outcome"] == "success"
    assert response["actor_type"] == "service"
    assert response["actor_identifier"] == "clinical-documentation-mcp"
    assert response["correlation_id"] == str(correlation_id)

    event_id = UUID(response["event_id"])
    event = patient_test_database.connection.execute(
        select(patient_test_database.tables["audit_events"]).where(
            patient_test_database.tables["audit_events"].c.id == event_id
        )
    ).mappings().one()
    assert event["action"] == "mcp.tool_invoked"
    assert event["record_type"] == "mcp_tool"
    assert event["outcome"] == "success"
    assert event["actor_user_id"] is None
    assert event["correlation_id"] == correlation_id
    assert event["details"] == {
        "workflow_stage": "manual_event",
        "tool_name": "health_check",
    }


@pytest.mark.anyio
async def test_invalid_public_action_is_rejected_without_recording(
    patient_test_database: PatientTestDatabase,
) -> None:
    record_id = uuid4()
    payload = _event_payload(
        action="clinical_note.persisted",
        record_id=str(record_id),
    )
    result = await _call_record_event(payload)

    assert result.is_error is True
    assert "not allowed" in result.content[0].text
    assert patient_test_database.connection.execute(
        select(patient_test_database.tables["audit_events"]).where(
            patient_test_database.tables["audit_events"].c.record_id
            == record_id
        )
    ).all() == []


@pytest.mark.anyio
async def test_outcome_must_match_action(
    patient_test_database: PatientTestDatabase,
) -> None:
    record_id = uuid4()
    payload = _event_payload(
        record_id=str(record_id),
        outcome="failure",
    )
    result = await _call_record_event(payload)

    assert result.is_error is True
    assert "outcome does not match" in result.content[0].text
    assert patient_test_database.connection.execute(
        select(patient_test_database.tables["audit_events"]).where(
            patient_test_database.tables["audit_events"].c.record_id == record_id
        )
    ).all() == []


@pytest.mark.anyio
async def test_missing_required_fields_are_rejected() -> None:
    result = await _call_record_event({"action": "mcp.tool_invoked"})

    assert result.is_error is True


@pytest.mark.anyio
async def test_sensitive_metadata_is_rejected(
    patient_test_database: PatientTestDatabase,
) -> None:
    record_id = uuid4()
    payload = _event_payload(
        record_id=str(record_id),
        details={"clinical_note": "Synthetic note text."},
    )
    result = await _call_record_event(payload)

    assert result.is_error is True
    assert "sensitive metadata" in result.content[0].text
    assert patient_test_database.connection.execute(
        select(patient_test_database.tables["audit_events"]).where(
            patient_test_database.tables["audit_events"].c.record_id
            == record_id
        )
    ).all() == []


@pytest.mark.anyio
async def test_existing_event_cannot_be_updated_or_deleted_through_tool(
    patient_test_database: PatientTestDatabase,
) -> None:
    result = await _call_record_event(_event_payload())
    assert result.is_error is not True
    event_id = UUID(result.structured_content["event_id"])

    update_attempt = await _call_record_event(
        _event_payload(action="audit_event.updated")
    )
    delete_attempt = await _call_record_event(
        _event_payload(action="audit_event.deleted")
    )

    assert update_attempt.is_error is True
    assert delete_attempt.is_error is True
    event = patient_test_database.connection.execute(
        select(patient_test_database.tables["audit_events"]).where(
            patient_test_database.tables["audit_events"].c.id == event_id
        )
    ).mappings().one()
    assert event["action"] == "mcp.tool_invoked"
    assert event["outcome"] == "success"


@pytest.mark.anyio
async def test_database_failure_returns_safe_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_session_factory() -> object:
        raise OperationalError(
            "SELECT 1",
            {},
            RuntimeError("synthetic database failure"),
        )

    monkeypatch.setattr(
        audit_event_tools,
        "get_session_factory",
        fail_session_factory,
    )
    result = await _call_record_event(_event_payload())

    assert result.is_error is True
    assert result.content[0].text.endswith(
        "Audit event recording is temporarily unavailable."
    )
    assert "synthetic database failure" not in result.content[0].text


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("action", "outcome"),
    [
        ("workflow.started", "success"),
        ("workflow.blocked", "failure"),
        ("workflow.rejected", "failure"),
    ],
)
async def test_workflow_events_are_recorded_with_code_only_details(
    patient_test_database: PatientTestDatabase, action: str, outcome: str
) -> None:
    consultation_id = uuid4()
    result = await _call_record_event(
        _event_payload(
            action=action,
            record_type="application",
            record_id=str(consultation_id),
            outcome=outcome,
            details={"workflow_type": "note", "auth_mode": "development"},
        )
    )

    assert result.is_error is not True
    event = patient_test_database.connection.execute(
        select(patient_test_database.tables["audit_events"]).where(
            patient_test_database.tables["audit_events"].c.record_id == consultation_id
        )
    ).mappings().one()
    assert (event["action"], event["outcome"]) == (action, outcome)
    assert event["details"] == {"workflow_type": "note", "auth_mode": "development"}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "details",
    [
        {"workflow_type": "Synthetic free text about a cough"},
        {"workflow_type": "note", "draft": "Synthetic note text"},
    ],
)
async def test_workflow_events_reject_free_text_details(
    patient_test_database: PatientTestDatabase, details: dict
) -> None:
    record_id = uuid4()
    result = await _call_record_event(
        _event_payload(
            action="workflow.rejected",
            record_type="application",
            record_id=str(record_id),
            outcome="failure",
            details=details,
        )
    )

    assert result.is_error is True
    assert patient_test_database.connection.execute(
        select(patient_test_database.tables["audit_events"]).where(
            patient_test_database.tables["audit_events"].c.record_id == record_id
        )
    ).all() == []
