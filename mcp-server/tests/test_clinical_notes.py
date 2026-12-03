"""Synthetic PostgreSQL tests for approval-gated clinical note saving."""

from datetime import date, datetime, timezone
from typing import Any
from uuid import UUID, uuid4

import pytest
from mcp import Client
from sqlalchemy import insert, select
from sqlalchemy.exc import OperationalError

from main import mcp
from services import clinical_notes
from services.clinical_notes import NOTE_SECTIONS
from tests.conftest import PatientTestDatabase


def _insert_patient(database: PatientTestDatabase) -> UUID:
    patient_id = uuid4()
    database.connection.execute(
        insert(database.tables["patients"]).values(
            id=patient_id,
            reference_code=f"SYNTHETIC-NOTE-{uuid4().hex}",
            given_name="Fictional",
            family_name="Note Patient",
            date_of_birth=date(1990, 5, 6),
        )
    )
    return patient_id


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


def _note_content() -> dict[str, str | None]:
    return {
        section: ("Synthetic test note content." if section == "assessment" else None)
        for section in NOTE_SECTIONS
    }


def _insert_approval(
    database: PatientTestDatabase,
    *,
    consultation_id: UUID,
    clinician_id: UUID,
    content: dict[str, str | None],
    decision: str = "approved",
    approved_version: int = 1,
    purpose: str = "clinical_note",
) -> UUID:
    _, content_hash = clinical_notes.serialize_note_content(content)
    approval_id = uuid4()
    database.connection.execute(
        insert(database.tables["approvals"]).values(
            id=approval_id,
            clinical_note_id=None,
            consultation_id=consultation_id,
            approved_content_hash=content_hash,
            approved_version=(
                approved_version if purpose == "clinical_note" else None
            ),
            purpose=purpose,
            follow_up_request_id=None,
            approving_user_id=clinician_id,
            decision=decision,
            consumed_at=None,
        )
    )
    return approval_id


async def _call_save(
    *,
    patient_id: UUID | str,
    consultation_id: UUID | str,
    approval_id: UUID | str,
    content: dict[str, Any],
):
    async with Client(mcp) as client:
        return await client.call_tool(
            "save_clinical_note",
            {
                "patient_id": str(patient_id),
                "consultation_id": str(consultation_id),
                "approval_id": str(approval_id),
                "content": content,
            },
        )


def _create_valid_approval(
    database: PatientTestDatabase,
    *,
    patient_id: UUID | None = None,
    clinician_id: UUID | None = None,
    consultation_id: UUID | None = None,
    content: dict[str, str | None] | None = None,
    decision: str = "approved",
) -> tuple[UUID, UUID, UUID, UUID, dict[str, str | None]]:
    patient_id = patient_id or _insert_patient(database)
    clinician_id = clinician_id or _insert_clinician(database)
    consultation_id = consultation_id or _insert_consultation(
        database,
        patient_id=patient_id,
        clinician_id=clinician_id,
    )
    content = content or _note_content()
    approval_id = _insert_approval(
        database,
        consultation_id=consultation_id,
        clinician_id=clinician_id,
        content=content,
        decision=decision,
    )
    return patient_id, clinician_id, consultation_id, approval_id, content


@pytest.mark.anyio
async def test_valid_approval_saves_note_and_consumes_approval(
    patient_test_database: PatientTestDatabase,
) -> None:
    patient_id, _, consultation_id, approval_id, content = _create_valid_approval(
        patient_test_database
    )

    result = await _call_save(
        patient_id=patient_id,
        consultation_id=consultation_id,
        approval_id=approval_id,
        content=content,
    )

    assert result.is_error is not True
    assert result.structured_content["status"] == "saved"
    assert result.structured_content["version"] == 1
    assert result.structured_content["approval_consumed"] is True
    note_id = UUID(result.structured_content["note_id"])
    note = patient_test_database.connection.execute(
        select(patient_test_database.tables["clinical_notes"]).where(
            patient_test_database.tables["clinical_notes"].c.id == note_id
        )
    ).mappings().one()
    approval = patient_test_database.connection.execute(
        select(patient_test_database.tables["approvals"]).where(
            patient_test_database.tables["approvals"].c.id == approval_id
        )
    ).mappings().one()

    assert note["consultation_id"] == consultation_id
    assert note["version"] == 1
    assert approval["clinical_note_id"] == note_id
    assert approval["consumed_at"] is not None
    audit_events = patient_test_database.connection.execute(
        select(patient_test_database.tables["audit_events"]).where(
            patient_test_database.tables["audit_events"].c.record_id.in_(
                [approval_id, note_id]
            )
        )
    ).mappings().all()
    assert {event["action"] for event in audit_events} == {
        "clinical_note.approval_verified",
        "clinical_note.persisted",
    }
    assert all(event["outcome"] == "success" for event in audit_events)
    assert all(
        event["actor_identifier"] == "clinical-documentation-mcp"
        for event in audit_events
    )


@pytest.mark.anyio
async def test_missing_approval_does_not_save_note(
    patient_test_database: PatientTestDatabase,
) -> None:
    patient_id, _, consultation_id, _, content = _create_valid_approval(
        patient_test_database
    )

    result = await _call_save(
        patient_id=patient_id,
        consultation_id=consultation_id,
        approval_id=uuid4(),
        content=content,
    )

    assert result.is_error is True
    assert "Approval not found" in result.content[0].text
    assert patient_test_database.connection.execute(
        select(patient_test_database.tables["clinical_notes"])
    ).all() == []
    assert patient_test_database.connection.execute(
        select(patient_test_database.tables["audit_events"]).where(
            patient_test_database.tables["audit_events"].c.consultation_id
            == consultation_id,
            patient_test_database.tables["audit_events"].c.action
            == "clinical_note.persisted",
        )
    ).all() == []
    rejection = patient_test_database.connection.execute(
        select(patient_test_database.tables["audit_events"]).where(
            patient_test_database.tables["audit_events"].c.consultation_id
            == consultation_id,
            patient_test_database.tables["audit_events"].c.action
            == "clinical_note.approval_rejected"
        )
    ).mappings().one()
    assert rejection["outcome"] == "failure"
    assert rejection["details"] == {
        "workflow_stage": "approval_verification",
        "detail_code": "approval_rejected",
    }


@pytest.mark.anyio
async def test_rejected_approval_does_not_save_note(
    patient_test_database: PatientTestDatabase,
) -> None:
    patient_id, _, consultation_id, approval_id, content = _create_valid_approval(
        patient_test_database,
        decision="rejected",
    )

    result = await _call_save(
        patient_id=patient_id,
        consultation_id=consultation_id,
        approval_id=approval_id,
        content=content,
    )

    assert result.is_error is True
    assert "not approved" in result.content[0].text


@pytest.mark.anyio
async def test_approval_for_another_patient_is_rejected(
    patient_test_database: PatientTestDatabase,
) -> None:
    patient_id, _, consultation_id, approval_id, content = _create_valid_approval(
        patient_test_database
    )
    other_patient_id = _insert_patient(patient_test_database)

    result = await _call_save(
        patient_id=other_patient_id,
        consultation_id=consultation_id,
        approval_id=approval_id,
        content=content,
    )

    assert result.is_error is True
    assert "Consultation not found" in result.content[0].text


@pytest.mark.anyio
async def test_approval_for_another_consultation_is_rejected(
    patient_test_database: PatientTestDatabase,
) -> None:
    patient_id, clinician_id, consultation_id, approval_id, content = (
        _create_valid_approval(patient_test_database)
    )
    other_consultation_id = _insert_consultation(
        patient_test_database,
        patient_id=patient_id,
        clinician_id=clinician_id,
    )

    result = await _call_save(
        patient_id=patient_id,
        consultation_id=other_consultation_id,
        approval_id=approval_id,
        content=content,
    )

    assert result.is_error is True
    assert "does not belong" in result.content[0].text


@pytest.mark.anyio
async def test_approval_from_another_clinician_is_rejected(
    patient_test_database: PatientTestDatabase,
) -> None:
    patient_id = _insert_patient(patient_test_database)
    clinician_id = _insert_clinician(patient_test_database)
    other_clinician_id = _insert_clinician(patient_test_database)
    consultation_id = _insert_consultation(
        patient_test_database,
        patient_id=patient_id,
        clinician_id=clinician_id,
    )
    content = _note_content()
    approval_id = _insert_approval(
        patient_test_database,
        consultation_id=consultation_id,
        clinician_id=other_clinician_id,
        content=content,
    )

    result = await _call_save(
        patient_id=patient_id,
        consultation_id=consultation_id,
        approval_id=approval_id,
        content=content,
    )

    assert result.is_error is True
    assert "does not belong" in result.content[0].text


@pytest.mark.anyio
async def test_modified_content_cannot_reuse_approval(
    patient_test_database: PatientTestDatabase,
) -> None:
    patient_id, _, consultation_id, approval_id, content = _create_valid_approval(
        patient_test_database
    )
    changed_content = dict(content)
    changed_content["assessment"] = "Different synthetic content."

    result = await _call_save(
        patient_id=patient_id,
        consultation_id=consultation_id,
        approval_id=approval_id,
        content=changed_content,
    )

    assert result.is_error is True
    assert "does not match this note content and version" in result.content[0].text


@pytest.mark.anyio
async def test_follow_up_approval_cannot_authorize_clinical_note(
    patient_test_database: PatientTestDatabase,
) -> None:
    patient_id = _insert_patient(patient_test_database)
    clinician_id = _insert_clinician(patient_test_database)
    consultation_id = _insert_consultation(
        patient_test_database,
        patient_id=patient_id,
        clinician_id=clinician_id,
    )
    content = _note_content()
    approval_id = _insert_approval(
        patient_test_database,
        consultation_id=consultation_id,
        clinician_id=clinician_id,
        content=content,
        purpose="follow_up_request",
    )

    result = await _call_save(
        patient_id=patient_id,
        consultation_id=consultation_id,
        approval_id=approval_id,
        content=content,
    )

    assert result.is_error is True
    assert "not for a clinical note" in result.content[0].text
    assert patient_test_database.connection.execute(
        select(patient_test_database.tables["clinical_notes"])
    ).all() == []
    assert patient_test_database.connection.execute(
        select(patient_test_database.tables["audit_events"]).where(
            patient_test_database.tables["audit_events"].c.consultation_id
            == consultation_id,
            patient_test_database.tables["audit_events"].c.action.in_(
                [
                    "clinical_note.approval_verified",
                    "clinical_note.persisted",
                ]
            ),
            patient_test_database.tables["audit_events"].c.outcome == "success",
        )
    ).all() == []


@pytest.mark.anyio
async def test_reused_approval_cannot_create_duplicate_note(
    patient_test_database: PatientTestDatabase,
) -> None:
    patient_id, _, consultation_id, approval_id, content = _create_valid_approval(
        patient_test_database
    )
    first = await _call_save(
        patient_id=patient_id,
        consultation_id=consultation_id,
        approval_id=approval_id,
        content=content,
    )
    second = await _call_save(
        patient_id=patient_id,
        consultation_id=consultation_id,
        approval_id=approval_id,
        content=content,
    )

    assert first.is_error is not True
    assert second.is_error is True
    assert "already been consumed" in second.content[0].text
    notes = patient_test_database.connection.execute(
        select(patient_test_database.tables["clinical_notes"])
    ).all()
    assert len(notes) == 1


@pytest.mark.anyio
async def test_invalid_ids_and_empty_note_content_are_rejected() -> None:
    invalid_id_result = await _call_save(
        patient_id="invalid",
        consultation_id=uuid4(),
        approval_id=uuid4(),
        content=_note_content(),
    )
    empty_content = {section: None for section in NOTE_SECTIONS}
    empty_result = await _call_save(
        patient_id=uuid4(),
        consultation_id=uuid4(),
        approval_id=uuid4(),
        content=empty_content,
    )

    assert invalid_id_result.is_error is True
    assert "must be valid UUIDs" in invalid_id_result.content[0].text
    assert empty_result.is_error is True
    assert "at least one non-empty section" in empty_result.content[0].text


@pytest.mark.anyio
async def test_unknown_patient_and_consultation_are_rejected(
    patient_test_database: PatientTestDatabase,
) -> None:
    patient_id, _, consultation_id, approval_id, content = _create_valid_approval(
        patient_test_database
    )
    unknown_patient = await _call_save(
        patient_id=uuid4(),
        consultation_id=consultation_id,
        approval_id=approval_id,
        content=content,
    )
    unknown_consultation = await _call_save(
        patient_id=patient_id,
        consultation_id=uuid4(),
        approval_id=approval_id,
        content=content,
    )

    assert unknown_patient.is_error is True
    assert "Patient not found" in unknown_patient.content[0].text
    assert unknown_consultation.is_error is True
    assert "Consultation not found" in unknown_consultation.content[0].text


@pytest.mark.anyio
async def test_database_failure_rolls_back_note_insert(
    patient_test_database: PatientTestDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    patient_id, _, consultation_id, approval_id, content = _create_valid_approval(
        patient_test_database
    )

    def fail_consuming_approval(*args: object, **kwargs: object) -> None:
        raise OperationalError(
            "UPDATE approvals",
            {"approval_id": str(approval_id)},
            RuntimeError("synthetic database failure"),
        )

    monkeypatch.setattr(clinical_notes, "_consume_approval", fail_consuming_approval)
    result = await _call_save(
        patient_id=patient_id,
        consultation_id=consultation_id,
        approval_id=approval_id,
        content=content,
    )

    assert result.is_error is True
    assert "temporarily unavailable" in result.content[0].text
    assert patient_test_database.connection.execute(
        select(patient_test_database.tables["clinical_notes"])
    ).all() == []
    assert patient_test_database.connection.execute(
        select(patient_test_database.tables["audit_events"]).where(
            patient_test_database.tables["audit_events"].c.consultation_id
            == consultation_id,
            patient_test_database.tables["audit_events"].c.action.in_(
                [
                    "clinical_note.approval_verified",
                    "clinical_note.persisted",
                ]
            ),
            patient_test_database.tables["audit_events"].c.outcome == "success",
        )
    ).all() == []
    approval = patient_test_database.connection.execute(
        select(patient_test_database.tables["approvals"]).where(
            patient_test_database.tables["approvals"].c.id == approval_id
        )
    ).mappings().one()
    assert approval["clinical_note_id"] is None
    assert approval["consumed_at"] is None
    failure_event = patient_test_database.connection.execute(
        select(patient_test_database.tables["audit_events"]).where(
            patient_test_database.tables["audit_events"].c.consultation_id
            == consultation_id,
            patient_test_database.tables["audit_events"].c.action
            == "clinical_note.save_failed"
        )
    ).mappings().one()
    assert failure_event["outcome"] == "failure"
    assert failure_event["details"]["detail_code"] == "database_error"


@pytest.mark.anyio
async def test_approval_for_non_next_version_is_rejected(
    patient_test_database: PatientTestDatabase,
) -> None:
    patient_id, clinician_id, consultation_id, _, content = _create_valid_approval(
        patient_test_database
    )
    approval_id = _insert_approval(
        patient_test_database,
        consultation_id=consultation_id,
        clinician_id=clinician_id,
        content=content,
        approved_version=2,
    )

    result = await _call_save(
        patient_id=patient_id,
        consultation_id=consultation_id,
        approval_id=approval_id,
        content=content,
    )

    assert result.is_error is True
    assert "does not match this note content and version" in result.content[0].text
