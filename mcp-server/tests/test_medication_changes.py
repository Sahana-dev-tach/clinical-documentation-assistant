"""Synthetic PostgreSQL tests for approval-gated medication changes (rolled back)."""

import json
from datetime import date, datetime, timezone
from typing import Any
from uuid import uuid4

import pytest
from mcp import Client
from sqlalchemy import insert, select

from main import mcp
from services.clinical_notes import NOTE_SECTIONS
from tests.conftest import PatientTestDatabase

pytestmark = pytest.mark.anyio

NEW_AMOXICILLIN = {
    "action": "new", "medication_id": None, "name": "Amoxicillin", "strength": "500 mg",
    "dose": "500 mg", "route": "oral", "frequency": "three times daily",
    "duration": "5 days", "start_date": None, "end_date": None,
}


def _setup(database: PatientTestDatabase) -> dict[str, Any]:
    patient_id, clinician_id, other_id = uuid4(), uuid4(), uuid4()
    consultation_id, second_consultation_id = uuid4(), uuid4()
    tables = database.tables
    database.connection.execute(insert(tables["patients"]).values(
        id=patient_id, reference_code=f"SYNTHETIC-MED-{uuid4().hex}",
        given_name="Fictional", family_name="Medication Patient", date_of_birth=date(1990, 1, 1)))
    for user_id in (clinician_id, other_id):
        database.connection.execute(insert(tables["users"]).values(
            id=user_id, email=f"synthetic-{uuid4().hex}@example.test",
            display_name="Fictional Clinician"))
    for cid in (consultation_id, second_consultation_id):
        database.connection.execute(insert(tables["consultations"]).values(
            id=cid, patient_id=patient_id, clinician_id=clinician_id,
            started_at=datetime.now(timezone.utc), status="in_progress"))
    ramipril = uuid4()
    database.connection.execute(insert(tables["medications"]).values(
        id=ramipril, patient_id=patient_id, name="Ramipril", dose="5 mg", route="oral",
        frequency="once daily", status="current"))
    return {"patient": str(patient_id), "clinician": str(clinician_id), "other": str(other_id),
            "consultation": str(consultation_id), "second": str(second_consultation_id),
            "ramipril": str(ramipril)}


async def _call(name: str, arguments: dict[str, Any]):
    async with Client(mcp) as client:
        return await client.call_tool(name, arguments)


async def _approve(ids: dict, changes: list[dict], *, approver: str | None = None,
                   consultation: str | None = None, review_confirmed: bool = True):
    return await _call("approve_medication_changes", {
        "patient_id": ids["patient"], "consultation_id": consultation or ids["consultation"],
        "approving_user_id": approver or ids["clinician"], "changes": changes,
        "review_confirmed": review_confirmed,
    })


async def _save(ids: dict, approval_id: str, changes: list[dict], *,
                consultation: str | None = None):
    return await _call("save_medication_changes", {
        "patient_id": ids["patient"], "consultation_id": consultation or ids["consultation"],
        "approval_id": approval_id, "changes": changes,
    })


def _medications(database: PatientTestDatabase, ids: dict) -> list[dict]:
    table = database.tables["medications"]
    return [dict(row) for row in database.connection.execute(
        select(table).where(table.c.patient_id == ids["patient"]).order_by(table.c.name)
    ).mappings()]


def _audit(database: PatientTestDatabase, ids: dict) -> list[dict]:
    table = database.tables["audit_events"]
    return [dict(row) for row in database.connection.execute(
        select(table.c.action, table.c.details).where(table.c.consultation_id == ids["consultation"])
    ).mappings()]


async def test_approved_new_prescription_is_saved_with_its_source(
    patient_test_database: PatientTestDatabase,
) -> None:
    ids = _setup(patient_test_database)
    approval = await _approve(ids, [NEW_AMOXICILLIN])
    assert approval.is_error is not True
    saved = await _save(ids, approval.structured_content["approval_id"], [NEW_AMOXICILLIN])

    assert saved.is_error is not True
    assert saved.structured_content["status"] == "saved"
    row = next(m for m in _medications(patient_test_database, ids) if m["name"] == "Amoxicillin")
    assert row["status"] == "current"
    assert (row["strength"], row["dose"], row["route"], row["frequency"], row["duration"]) == (
        "500 mg", "500 mg", "oral", "three times daily", "5 days")
    assert str(row["consultation_id"]) == ids["consultation"]
    assert str(row["prescribed_by_user_id"]) == ids["clinician"]
    assert str(row["approval_id"]) == approval.structured_content["approval_id"]
    approvals = patient_test_database.tables["approvals"]
    stored = patient_test_database.connection.execute(
        select(approvals).where(approvals.c.id == row["approval_id"])).mappings().one()
    assert stored["purpose"] == "medication_changes" and stored["consumed_at"] is not None

    events = _audit(patient_test_database, ids)
    persisted = next(e for e in events if e["action"] == "medication.changes_persisted")
    assert persisted["details"]["new_count"] == 1
    assert "Amoxicillin" not in json.dumps([e["details"] for e in events])


async def test_cannot_save_without_an_approval(patient_test_database: PatientTestDatabase) -> None:
    ids = _setup(patient_test_database)
    result = await _save(ids, str(uuid4()), [NEW_AMOXICILLIN])
    assert result.is_error is True
    assert [m["name"] for m in _medications(patient_test_database, ids)] == ["Ramipril"]


async def test_changed_content_does_not_match_the_approval(
    patient_test_database: PatientTestDatabase,
) -> None:
    ids = _setup(patient_test_database)
    approval = await _approve(ids, [NEW_AMOXICILLIN])
    changed = {**NEW_AMOXICILLIN, "dose": "1 g"}

    result = await _save(ids, approval.structured_content["approval_id"], [changed])
    assert result.is_error is True
    assert "does not match" in result.content[0].text
    assert [m["name"] for m in _medications(patient_test_database, ids)] == ["Ramipril"]


async def test_an_approval_is_single_use(patient_test_database: PatientTestDatabase) -> None:
    ids = _setup(patient_test_database)
    approval_id = (await _approve(ids, [NEW_AMOXICILLIN])).structured_content["approval_id"]

    assert (await _save(ids, approval_id, [NEW_AMOXICILLIN])).is_error is not True
    replay = await _save(ids, approval_id, [NEW_AMOXICILLIN])
    assert replay.is_error is True
    assert sum(m["name"] == "Amoxicillin" for m in _medications(patient_test_database, ids)) == 1


async def test_a_note_approval_cannot_authorise_medication_changes(
    patient_test_database: PatientTestDatabase,
) -> None:
    ids = _setup(patient_test_database)
    note = {s: ("Synthetic." if s == "assessment" else None) for s in NOTE_SECTIONS}
    note_approval = await _call("approve_clinical_note", {
        "patient_id": ids["patient"], "consultation_id": ids["consultation"],
        "approving_user_id": ids["clinician"], "content": note, "review_confirmed": True})

    result = await _save(ids, note_approval.structured_content["approval_id"], [NEW_AMOXICILLIN])
    assert result.is_error is True
    assert "not for medication changes" in result.content[0].text


async def test_approval_for_another_consultation_is_rejected(
    patient_test_database: PatientTestDatabase,
) -> None:
    ids = _setup(patient_test_database)
    approval_id = (await _approve(ids, [NEW_AMOXICILLIN])).structured_content["approval_id"]

    result = await _save(ids, approval_id, [NEW_AMOXICILLIN], consultation=ids["second"])
    assert result.is_error is True
    assert [m["name"] for m in _medications(patient_test_database, ids)] == ["Ramipril"]


async def test_only_the_consultation_clinician_may_approve_and_review_must_be_confirmed(
    patient_test_database: PatientTestDatabase,
) -> None:
    ids = _setup(patient_test_database)
    assert (await _approve(ids, [NEW_AMOXICILLIN], approver=ids["other"])).is_error is True
    assert (await _approve(ids, [NEW_AMOXICILLIN], review_confirmed=False)).is_error is True


@pytest.mark.parametrize("missing", ["frequency", "dose_and_strength"])
async def test_incomplete_prescriptions_cannot_be_approved(
    patient_test_database: PatientTestDatabase, missing: str
) -> None:
    ids = _setup(patient_test_database)
    change = {**NEW_AMOXICILLIN}
    if missing == "frequency":
        change["frequency"] = None
    else:
        change["dose"] = change["strength"] = None
    result = await _approve(ids, [change])
    assert result.is_error is True
    assert "dose or strength and a frequency" in result.content[0].text


async def test_change_keeps_the_old_row_as_history(patient_test_database: PatientTestDatabase) -> None:
    ids = _setup(patient_test_database)
    change = {"action": "change", "medication_id": ids["ramipril"], "name": "Ramipril",
              "strength": None, "dose": "10 mg", "route": "oral", "frequency": "once daily",
              "duration": None, "start_date": None, "end_date": None}
    approval_id = (await _approve(ids, [change])).structured_content["approval_id"]
    saved = await _save(ids, approval_id, [change])

    assert saved.structured_content["ended_medication_ids"] == [ids["ramipril"]]
    rows = {str(m["id"]): m for m in _medications(patient_test_database, ids)}
    old = rows[ids["ramipril"]]
    assert old["status"] == "historical" and old["dose"] == "5 mg"
    assert str(old["ended_in_consultation_id"]) == ids["consultation"]
    new = rows[saved.structured_content["created_medication_ids"][0]]
    assert new["status"] == "current" and new["dose"] == "10 mg"
    assert str(new["replaces_medication_id"]) == ids["ramipril"]

    record = await _call("get_patient_record", {
        "patient_id": ids["patient"], "consultation_id": ids["second"],
        "requesting_user_id": ids["clinician"]})
    current = record.structured_content["current_medications"]["items"]
    history = record.structured_content["medication_history"]["items"]
    assert [(m["name"], m["dose"]) for m in current] == [("Ramipril", "10 mg")]
    assert [(m["name"], m["dose"]) for m in history] == [("Ramipril", "5 mg")]


async def test_discontinue_then_a_second_discontinue_is_refused(
    patient_test_database: PatientTestDatabase,
) -> None:
    ids = _setup(patient_test_database)
    stop = {"action": "discontinue", "medication_id": ids["ramipril"], "name": "Ramipril",
            "strength": None, "dose": None, "route": None, "frequency": None,
            "duration": None, "start_date": None, "end_date": "2026-11-26"}
    first = (await _approve(ids, [stop])).structured_content["approval_id"]
    assert (await _save(ids, first, [stop])).is_error is not True
    row = _medications(patient_test_database, ids)[0]
    assert row["status"] == "historical" and row["ended_on"] == date(2026, 11, 26)

    second = (await _approve(ids, [stop], consultation=ids["second"])).structured_content["approval_id"]
    result = await _save(ids, second, [stop], consultation=ids["second"])
    assert result.is_error is True
    assert "not active" in result.content[0].text


async def test_a_batch_is_all_or_nothing(patient_test_database: PatientTestDatabase) -> None:
    ids = _setup(patient_test_database)
    wrong_target = {"action": "discontinue", "medication_id": str(uuid4()), "name": "Ramipril",
                    "strength": None, "dose": None, "route": None, "frequency": None,
                    "duration": None, "start_date": None, "end_date": None}
    batch = [NEW_AMOXICILLIN, wrong_target]
    approval_id = (await _approve(ids, batch)).structured_content["approval_id"]

    assert (await _save(ids, approval_id, batch)).is_error is True
    assert [(m["name"], m["status"]) for m in _medications(patient_test_database, ids)] == [
        ("Ramipril", "current")]
    approvals = patient_test_database.tables["approvals"]
    unused = patient_test_database.connection.execute(
        select(approvals.c.consumed_at).where(approvals.c.id == approval_id)).scalar_one()
    assert unused is None
