"""Synthetic PostgreSQL tests for approval creation followed by the existing gates."""

from datetime import date, datetime, timezone
from typing import Any
from uuid import UUID, uuid4

import pytest
from mcp import Client
from sqlalchemy import insert, select

from main import mcp
from services.clinical_notes import NOTE_SECTIONS
from tests.conftest import PatientTestDatabase


def _setup(
    database: PatientTestDatabase, *, status: str = "in_progress"
) -> tuple[str, str, str]:
    patient_id, clinician_id, consultation_id = uuid4(), uuid4(), uuid4()
    database.connection.execute(
        insert(database.tables["patients"]).values(
            id=patient_id,
            reference_code=f"SYNTHETIC-APPROVAL-{uuid4().hex}",
            given_name="Fictional",
            family_name="Approval Patient",
            date_of_birth=date(1991, 7, 8),
        )
    )
    database.connection.execute(
        insert(database.tables["users"]).values(
            id=clinician_id,
            email=f"synthetic-{uuid4().hex}@example.test",
            display_name="Fictional Clinician",
        )
    )
    database.connection.execute(
        insert(database.tables["consultations"]).values(
            id=consultation_id,
            patient_id=patient_id,
            clinician_id=clinician_id,
            started_at=datetime.now(timezone.utc),
            status=status,
        )
    )
    return str(patient_id), str(consultation_id), str(clinician_id)


def _note() -> dict[str, str]:
    return {
        section: (
            "Synthetic assessment text."
            if section == "assessment"
            else "Not documented in this consultation."
        )
        for section in NOTE_SECTIONS
    }


def _follow_up() -> dict[str, Any]:
    return {
        "follow_up_type": "Synthetic review",
        "requested_interval_value": 2,
        "requested_interval_unit": "weeks",
        "clinical_reason": "Synthetic reason for review.",
        "patient_response": "accepted",
    }


async def _call(name: str, arguments: dict[str, Any]):
    async with Client(mcp) as client:
        return await client.call_tool(name, arguments)


async def _approve_note(ids: tuple[str, str, str], content: dict, **overrides: Any):
    patient_id, consultation_id, clinician_id = ids
    return await _call(
        "approve_clinical_note",
        {
            "patient_id": patient_id,
            "consultation_id": consultation_id,
            "approving_user_id": clinician_id,
            "content": content,
            "review_confirmed": True,
            **overrides,
        },
    )


async def _save_note(ids: tuple[str, str, str], content: dict, approval_id: str):
    patient_id, consultation_id, _ = ids
    return await _call(
        "save_clinical_note",
        {
            "patient_id": patient_id,
            "consultation_id": consultation_id,
            "approval_id": approval_id,
            "content": content,
        },
    )


def _audit_actions(database: PatientTestDatabase, consultation_id: str) -> list[str]:
    audit = database.tables["audit_events"]
    return [
        row.action
        for row in database.connection.execute(
            select(audit.c.action, audit.c.details)
            .where(audit.c.consultation_id == UUID(consultation_id))
            .order_by(audit.c.occurred_at)
        )
    ]


@pytest.mark.anyio
async def test_approved_note_is_saved_by_existing_gate(
    patient_test_database: PatientTestDatabase,
) -> None:
    ids = _setup(patient_test_database)
    content = _note()

    approval = await _approve_note(ids, content)
    assert approval.is_error is not True
    assert approval.structured_content["approved_version"] == 1
    assert len(approval.structured_content["content_hash"]) == 64

    saved = await _save_note(ids, content, approval.structured_content["approval_id"])

    assert saved.is_error is not True
    assert saved.structured_content["status"] == "saved"
    actions = _audit_actions(patient_test_database, ids[1])
    assert actions[0] == "clinical_note.approval_recorded"
    assert "clinical_note.persisted" in actions


@pytest.mark.anyio
async def test_approval_audit_details_contain_codes_only(
    patient_test_database: PatientTestDatabase,
) -> None:
    ids = _setup(patient_test_database)
    approval = await _approve_note(ids, _note())

    audit = patient_test_database.tables["audit_events"]
    row = patient_test_database.connection.execute(
        select(audit).where(
            audit.c.record_id == UUID(approval.structured_content["approval_id"])
        )
    ).mappings().one()
    assert row["details"] == {
        "workflow_stage": "approval_recording",
        "status": "approved",
        "auth_mode": "development",
        "resource_version": 1,
    }
    assert "Synthetic assessment" not in str(dict(row))


@pytest.mark.anyio
async def test_content_edited_after_approval_is_rejected_on_save(
    patient_test_database: PatientTestDatabase,
) -> None:
    ids = _setup(patient_test_database)
    approval = await _approve_note(ids, _note())
    edited = {**_note(), "assessment": "Synthetic edited assessment."}

    saved = await _save_note(ids, edited, approval.structured_content["approval_id"])

    assert saved.is_error is True
    assert "does not match" in saved.content[0].text


@pytest.mark.anyio
async def test_consumed_approval_cannot_be_reused(
    patient_test_database: PatientTestDatabase,
) -> None:
    ids = _setup(patient_test_database)
    content = _note()
    approval_id = (await _approve_note(ids, content)).structured_content["approval_id"]
    assert (await _save_note(ids, content, approval_id)).is_error is not True

    second = await _save_note(ids, content, approval_id)

    assert second.is_error is True


@pytest.mark.anyio
async def test_review_must_be_confirmed(
    patient_test_database: PatientTestDatabase,
) -> None:
    ids = _setup(patient_test_database)

    result = await _approve_note(ids, _note(), review_confirmed=False)

    assert result.is_error is True
    assert "review_confirmed must be true" in result.content[0].text
    assert _audit_actions(patient_test_database, ids[1]) == []


@pytest.mark.anyio
async def test_only_consultation_clinician_may_approve(
    patient_test_database: PatientTestDatabase,
) -> None:
    ids = _setup(patient_test_database)
    other_ids = _setup(patient_test_database)

    result = await _approve_note(ids, _note(), approving_user_id=other_ids[2])

    assert result.is_error is True
    assert "Only the consultation's clinician" in result.content[0].text
    assert _audit_actions(patient_test_database, ids[1]) == [
        "clinical_note.approval_refused"
    ]


@pytest.mark.anyio
async def test_cancelled_consultation_cannot_be_approved(
    patient_test_database: PatientTestDatabase,
) -> None:
    ids = _setup(patient_test_database, status="cancelled")

    result = await _approve_note(ids, _note())

    assert result.is_error is True
    assert "in-progress or completed" in result.content[0].text


@pytest.mark.anyio
async def test_invalid_note_content_is_rejected_by_shared_serializer(
    patient_test_database: PatientTestDatabase,
) -> None:
    ids = _setup(patient_test_database)

    result = await _approve_note(ids, {"unsupported_section": "Synthetic"})

    assert result.is_error is True
    assert "unsupported note section" in result.content[0].text


@pytest.mark.anyio
async def test_approved_follow_up_is_created_as_pending_scheduling(
    patient_test_database: PatientTestDatabase,
) -> None:
    ids = _setup(patient_test_database)
    patient_id, consultation_id, clinician_id = ids

    approval = await _call(
        "approve_follow_up_request",
        {
            "patient_id": patient_id,
            "consultation_id": consultation_id,
            "approving_user_id": clinician_id,
            "review_confirmed": True,
            **_follow_up(),
        },
    )
    assert approval.is_error is not True
    assert approval.structured_content["approved_version"] is None

    created = await _call(
        "create_follow_up_request",
        {
            "patient_id": patient_id,
            "consultation_id": consultation_id,
            "approval_id": approval.structured_content["approval_id"],
            **_follow_up(),
        },
    )

    assert created.is_error is not True
    assert created.structured_content["status"] == "pending_scheduling"


@pytest.mark.anyio
async def test_note_approval_cannot_create_follow_up(
    patient_test_database: PatientTestDatabase,
) -> None:
    ids = _setup(patient_test_database)
    patient_id, consultation_id, _ = ids
    note_approval = await _approve_note(ids, _note())

    created = await _call(
        "create_follow_up_request",
        {
            "patient_id": patient_id,
            "consultation_id": consultation_id,
            "approval_id": note_approval.structured_content["approval_id"],
            **_follow_up(),
        },
    )

    assert created.is_error is True


@pytest.mark.anyio
async def test_follow_up_without_patient_acceptance_cannot_be_approved(
    patient_test_database: PatientTestDatabase,
) -> None:
    patient_id, consultation_id, clinician_id = _setup(patient_test_database)

    result = await _call(
        "approve_follow_up_request",
        {
            "patient_id": patient_id,
            "consultation_id": consultation_id,
            "approving_user_id": clinician_id,
            "review_confirmed": True,
            **{**_follow_up(), "patient_response": "not_documented"},
        },
    )

    assert result.is_error is True
    assert "explicit patient acceptance" in result.content[0].text


def _note_count(database: PatientTestDatabase, consultation_id: str) -> int:
    notes = database.tables["clinical_notes"]
    return len(
        database.connection.execute(
            select(notes.c.id).where(notes.c.consultation_id == UUID(consultation_id))
        ).all()
    )


@pytest.mark.anyio
async def test_signed_note_locks_consultation_against_new_approvals(
    patient_test_database: PatientTestDatabase,
) -> None:
    ids = _setup(patient_test_database)
    first = await _approve_note(ids, _note())
    saved = await _save_note(ids, _note(), first.structured_content["approval_id"])
    assert saved.is_error is not True

    changed = {**_note(), "assessment": "Synthetic changed assessment."}
    second = await _approve_note(ids, changed)

    assert second.is_error is True
    assert "already has a signed clinical note" in second.content[0].text
    assert _note_count(patient_test_database, ids[1]) == 1
    assert _audit_actions(patient_test_database, ids[1])[-1] == "clinical_note.approval_refused"


@pytest.mark.anyio
async def test_second_draft_approved_before_signing_cannot_be_saved(
    patient_test_database: PatientTestDatabase,
) -> None:
    """Two drafts approved while no note existed: only the first one can be signed."""
    ids = _setup(patient_test_database)
    changed = {**_note(), "assessment": "Synthetic second draft assessment."}
    first = await _approve_note(ids, _note())
    second = await _approve_note(ids, changed)
    assert second.structured_content["approved_version"] == 1

    assert (await _save_note(ids, _note(), first.structured_content["approval_id"])).is_error is not True
    late = await _save_note(ids, changed, second.structured_content["approval_id"])

    assert late.is_error is True
    assert "Signed notes are locked" in late.content[0].text
    assert _note_count(patient_test_database, ids[1]) == 1
    assert _audit_actions(patient_test_database, ids[1])[-1] == "clinical_note.locked"


@pytest.mark.anyio
async def test_signing_the_note_completes_an_in_progress_consultation(
    patient_test_database: PatientTestDatabase,
) -> None:
    ids = _setup(patient_test_database, status="in_progress")
    approval = await _approve_note(ids, _note())
    saved = await _save_note(ids, _note(), approval.structured_content["approval_id"])

    assert saved.is_error is not True
    assert saved.structured_content["consultation_status"] == "completed"
    consultations = patient_test_database.tables["consultations"]
    row = patient_test_database.connection.execute(
        select(consultations.c.status, consultations.c.ended_at)
        .where(consultations.c.id == UUID(ids[1]))
    ).one()
    assert row.status == "completed"
    assert row.ended_at is not None
    assert "consultation.completed" in _audit_actions(patient_test_database, ids[1])


@pytest.mark.anyio
async def test_note_cannot_be_approved_for_a_completed_visit_without_a_note(
    patient_test_database: PatientTestDatabase,
) -> None:
    ids = _setup(patient_test_database, status="completed")

    approval = await _approve_note(ids, _note())

    assert approval.is_error is True
    assert "only be approved for an in-progress visit" in approval.content[0].text
    assert _audit_actions(patient_test_database, ids[1])[-1] == "clinical_note.approval_refused"
