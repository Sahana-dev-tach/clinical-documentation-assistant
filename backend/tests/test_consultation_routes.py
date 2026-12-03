"""GET /api/consultations: the doctor dashboard's read-only, clinician-scoped list."""

from collections.abc import Generator
from datetime import date, datetime, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.api import consultation_routes
from app.core.dev_identity import ClinicianIdentity
from app.main import app
from app.models import Consultation, Patient, User
from tests.synthetic_clinical import CLINICIAN_ID

ROW = {
    "consultation_id": "c-1", "status": "completed", "started_at": "2026-01-01T09:00:00+00:00",
    "patient": {"id": "p-1", "reference_code": "SYNTHETIC-1", "given_name": "Fictional",
                "family_name": "Patient", "date_of_birth": None},
}


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    with TestClient(app) as test_client:
        app.state.clinician_identity = ClinicianIdentity(user_id=CLINICIAN_ID)
        yield test_client
    app.state.clinician_identity = None


def test_without_identity_is_401(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(consultation_routes, "load_consultations", lambda _: [ROW])
    with TestClient(app) as test_client:
        assert test_client.get("/api/consultations").status_code == 401


def test_lists_only_the_current_clinicians_consultations(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked_for = []

    def load(clinician_id):
        asked_for.append(clinician_id)
        return [ROW]

    monkeypatch.setattr(consultation_routes, "load_consultations", load)
    response = client.get("/api/consultations")

    assert response.status_code == 200
    assert response.json() == [ROW]
    assert asked_for == [CLINICIAN_ID]


def test_database_failure_is_503(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(_):
        raise OperationalError("SELECT", {}, Exception("down"))

    monkeypatch.setattr(consultation_routes, "load_consultations", fail)
    response = client.get("/api/consultations")

    assert response.status_code == 503


def test_query_returns_basic_fields_for_own_consultations_only(db_session: Session) -> None:
    unique = uuid4().hex
    mine = User(email=f"mine-{unique}@example.invalid", display_name="Fictional Clinician A")
    other = User(email=f"other-{unique}@example.invalid", display_name="Fictional Clinician B")
    patient = Patient(reference_code=f"SYNTHETIC-DASH-{unique}", given_name="Fictional",
                      family_name="Dashboard Patient", date_of_birth=date(1980, 1, 1))
    db_session.add_all([mine, other, patient])
    db_session.flush()
    own = Consultation(patient=patient, clinician=mine, status="completed",
                       started_at=datetime(2026, 1, 2, 9, tzinfo=timezone.utc))
    not_own = Consultation(patient=patient, clinician=other, status="completed",
                           started_at=datetime(2026, 1, 3, 9, tzinfo=timezone.utc))
    db_session.add_all([own, not_own])
    db_session.flush()

    rows = consultation_routes.query_consultations(db_session, mine.id)

    assert rows == [{
        "consultation_id": str(own.id),
        "status": "completed",
        "started_at": "2026-01-02T09:00:00+00:00",
        "last_activity_at": "2026-01-02T09:00:00+00:00",
        "saved_note_count": 0,
        "latest_follow_up_status": None,
        "pending_follow_up_count": 0,
        "follow_up_missing": False,
        "follow_up_not_needed_reason": None,
        "patient": {
            "id": str(patient.id), "reference_code": patient.reference_code,
            "given_name": "Fictional", "family_name": "Dashboard Patient",
            "date_of_birth": "1980-01-01",
        },
    }]


def test_last_activity_is_the_latest_signed_note(db_session: Session) -> None:
    from app.models import ClinicalNote

    unique = uuid4().hex
    mine = User(email=f"mine-{unique}@example.invalid", display_name="Fictional Clinician A")
    patient = Patient(reference_code=f"SYNTHETIC-DASH-{unique}", given_name="Fictional",
                      family_name="Activity Patient", date_of_birth=None)
    db_session.add_all([mine, patient])
    db_session.flush()
    old_visit = Consultation(patient=patient, clinician=mine, status="completed",
                             started_at=datetime(2026, 1, 2, 9, tzinfo=timezone.utc))
    db_session.add(old_visit)
    db_session.flush()
    signed_at = datetime(2026, 11, 30, 15, tzinfo=timezone.utc)
    db_session.add(ClinicalNote(consultation_id=old_visit.id, author_id=mine.id, version=1,
                                content="{}", created_at=signed_at))
    db_session.flush()

    [row] = consultation_routes.query_consultations(db_session, mine.id)

    assert row["started_at"] == "2026-01-02T09:00:00+00:00"
    assert row["last_activity_at"] == signed_at.isoformat()


@pytest.mark.parametrize(
    ("plan", "request_status", "decision", "missing"),
    [
        ("Review in 2 weeks.", None, None, True),
        ("Not documented in this consultation.", None, None, False),
        ("Review in 2 weeks.", "pending_scheduling", None, False),
        ("Review in 2 weeks.", "rejected", None, True),  # a rejected request does not count
        ("Review in 2 weeks.", None, "arranged_elsewhere", False),
    ],
)
def test_follow_up_missing_flag(db_session: Session, plan, request_status, decision, missing) -> None:
    import json

    from app.models import ClinicalNote, FollowUpRequest

    unique = uuid4().hex
    mine = User(email=f"mine-{unique}@example.invalid", display_name="Fictional Clinician A")
    patient = Patient(reference_code=f"SYNTHETIC-DASH-{unique}", given_name="Fictional",
                      family_name="Follow-up Patient", date_of_birth=None)
    db_session.add_all([mine, patient])
    db_session.flush()
    visit = Consultation(
        patient=patient, clinician=mine, status="completed",
        started_at=datetime(2026, 1, 2, 9, tzinfo=timezone.utc),
        follow_up_not_needed_reason=decision,
        follow_up_not_needed_at=datetime(2026, 1, 3, tzinfo=timezone.utc) if decision else None,
    )
    db_session.add(visit)
    db_session.flush()
    db_session.add(ClinicalNote(consultation_id=visit.id, author_id=mine.id, version=1,
                                content=json.dumps({"follow_up_plan": plan})))
    if request_status:
        db_session.add(FollowUpRequest(
            consultation_id=visit.id, requested_by_user_id=mine.id,
            status=request_status, description="Synthetic follow-up request.",
        ))
    db_session.flush()

    [row] = consultation_routes.query_consultations(db_session, mine.id)

    assert row["follow_up_missing"] is missing
    assert row["follow_up_not_needed_reason"] == decision
