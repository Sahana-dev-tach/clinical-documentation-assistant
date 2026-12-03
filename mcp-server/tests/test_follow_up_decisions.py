"""Synthetic PostgreSQL tests for recording "no follow-up request needed"."""

from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from tests.conftest import PatientTestDatabase
from tests.test_approvals import (
    _approve_note,
    _audit_actions,
    _call,
    _follow_up,
    _note,
    _save_note,
    _setup,
)


async def _signed(database: PatientTestDatabase) -> tuple[str, str, str]:
    ids = _setup(database)
    approval = await _approve_note(ids, _note())
    assert (await _save_note(ids, _note(), approval.structured_content["approval_id"])).is_error is not True
    return ids


async def _not_needed(ids: tuple[str, str, str], reason: str = "arranged_elsewhere", **overrides):
    patient_id, consultation_id, clinician_id = ids
    return await _call("record_follow_up_not_needed", {
        "patient_id": patient_id, "consultation_id": consultation_id,
        "clinician_user_id": clinician_id, "reason": reason, **overrides,
    })


def _decision(database: PatientTestDatabase, consultation_id: str):
    consultations = database.tables["consultations"]
    return database.connection.execute(
        select(consultations.c.follow_up_not_needed_reason, consultations.c.follow_up_not_needed_at)
        .where(consultations.c.id == UUID(consultation_id))
    ).one()


@pytest.mark.anyio
async def test_decision_is_recorded_with_a_reason_code_and_audited(
    patient_test_database: PatientTestDatabase,
) -> None:
    ids = await _signed(patient_test_database)

    result = await _not_needed(ids, "patient_declined")

    assert result.is_error is not True
    assert result.structured_content["follow_up_not_needed_reason"] == "patient_declined"
    reason, recorded_at = _decision(patient_test_database, ids[1])
    assert reason == "patient_declined" and recorded_at is not None
    assert _audit_actions(patient_test_database, ids[1])[-1] == "follow_up.not_needed_recorded"


@pytest.mark.anyio
async def test_decision_needs_a_signed_note(patient_test_database: PatientTestDatabase) -> None:
    ids = _setup(patient_test_database)

    result = await _not_needed(ids)

    assert result.is_error is True
    assert "no signed note" in result.content[0].text
    assert _decision(patient_test_database, ids[1]).follow_up_not_needed_reason is None


@pytest.mark.anyio
async def test_decision_is_refused_when_a_follow_up_request_exists(
    patient_test_database: PatientTestDatabase,
) -> None:
    ids = await _signed(patient_test_database)
    patient_id, consultation_id, clinician_id = ids
    approval = await _call("approve_follow_up_request", {
        "patient_id": patient_id, "consultation_id": consultation_id,
        "approving_user_id": clinician_id, "review_confirmed": True, **_follow_up(),
    })
    created = await _call("create_follow_up_request", {
        "patient_id": patient_id, "consultation_id": consultation_id,
        "approval_id": approval.structured_content["approval_id"], **_follow_up(),
    })
    assert created.is_error is not True

    result = await _not_needed(ids)

    assert result.is_error is True
    assert "already has a follow-up request" in result.content[0].text


@pytest.mark.anyio
async def test_decision_is_recorded_once_by_the_consultations_clinician_only(
    patient_test_database: PatientTestDatabase,
) -> None:
    ids = await _signed(patient_test_database)

    other = await _not_needed(ids, clinician_user_id=str(uuid4()))
    invalid = await _not_needed(ids, "because I said so")
    first = await _not_needed(ids)
    second = await _not_needed(ids, "plan_changed")

    assert other.is_error is True and "consultation's clinician" in other.content[0].text
    assert invalid.is_error is True and "reason must be one of" in invalid.content[0].text
    assert first.is_error is not True
    assert second.is_error is True and "already been recorded" in second.content[0].text
    assert _decision(patient_test_database, ids[1]).follow_up_not_needed_reason == "arranged_elsewhere"
