"""GET /api/follow-up-requests: the pending follow-ups list, and its agreement with the
dashboard count. Synthetic data only; database tests roll back."""

from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.api import consultation_routes, follow_up_routes
from app.core.dev_identity import ClinicianIdentity
from app.main import app
from app.models import Consultation, FollowUpRequest, Patient, User
from tests.synthetic_clinical import CLINICIAN_ID

T0 = datetime(2026, 3, 1, 9, tzinfo=timezone.utc)


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    with TestClient(app) as test_client:
        app.state.clinician_identity = ClinicianIdentity(user_id=CLINICIAN_ID)
        yield test_client
    app.state.clinician_identity = None


# ---- route behaviour (no database) ----------------------------------------------------

def test_without_identity_is_401(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(follow_up_routes, "load_follow_up_requests", lambda *_: [])
    with TestClient(app) as test_client:
        assert test_client.get("/api/follow-up-requests").status_code == 401


def test_defaults_to_pending_scheduling_for_the_current_clinician(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = []
    monkeypatch.setattr(follow_up_routes, "load_follow_up_requests",
                        lambda clinician_id, status: asked.append((clinician_id, status)) or [])

    assert client.get("/api/follow-up-requests").json() == []
    assert client.get("/api/follow-up-requests?status=rejected").status_code == 200
    assert asked == [(CLINICIAN_ID, "pending_scheduling"), (CLINICIAN_ID, "rejected")]


def test_unknown_status_is_422(client: TestClient) -> None:
    assert client.get("/api/follow-up-requests?status=booked").status_code == 422


def test_database_failure_is_503(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_):
        raise OperationalError("SELECT", {}, Exception("down"))

    monkeypatch.setattr(follow_up_routes, "load_follow_up_requests", fail)
    assert client.get("/api/follow-up-requests").status_code == 503


# ---- query behaviour (PostgreSQL test database) ----------------------------------------

def _request(consultation: Consultation, clinician: User, status: str, minutes: int,
             **fields) -> FollowUpRequest:
    values = {
        "description": f"Synthetic reason {minutes}", "follow_up_type": "routine review",
        "requested_interval_value": 2, "requested_interval_unit": "weeks",
        "patient_response": "accepted",
    }
    values.update(fields)
    return FollowUpRequest(consultation=consultation, requested_by_user_id=clinician.id,
                           status=status, created_at=T0 + timedelta(minutes=minutes), **values)


@pytest.fixture
def follow_up_data(db_session: Session) -> dict:
    unique = uuid4().hex
    mine = User(email=f"mine-{unique}@example.invalid", display_name="Fictional Clinician A")
    other = User(email=f"other-{unique}@example.invalid", display_name="Fictional Clinician B")
    alice = Patient(reference_code=f"SYNTHETIC-FU-A-{unique}", given_name="Fictional",
                    family_name="Patient A")
    bob = Patient(reference_code=f"SYNTHETIC-FU-B-{unique}", given_name="Fictional",
                  family_name="Patient B")
    db_session.add_all([mine, other, alice, bob])
    db_session.flush()
    alice_1 = Consultation(patient=alice, clinician=mine, status="completed", started_at=T0)
    alice_2 = Consultation(patient=alice, clinician=mine, status="completed",
                           started_at=T0 + timedelta(days=1))
    bob_1 = Consultation(patient=bob, clinician=mine, status="completed", started_at=T0)
    not_mine = Consultation(patient=bob, clinician=other, status="completed", started_at=T0)
    db_session.add_all([alice_1, alice_2, bob_1, not_mine])
    db_session.flush()
    rows = {
        # Alice: two pending requests on one consultation, one on another.
        "a1": _request(alice_1, mine, "pending_scheduling", 1),
        "a2": _request(alice_1, mine, "pending_scheduling", 2),
        "a3": _request(alice_2, mine, "pending_scheduling", 3),
        # Bob: a pending request followed by a newer rejected one, plus excluded statuses.
        "b1": _request(bob_1, mine, "pending_scheduling", 4),
        "b2": _request(bob_1, mine, "rejected", 5),
        "b3": _request(bob_1, mine, "cancelled", 6),
        "b4": _request(bob_1, mine, "scheduled", 7, scheduled_for=T0 + timedelta(days=14)),
        # Another clinician's pending request.
        "x1": _request(not_mine, other, "pending_scheduling", 8),
    }
    db_session.add_all(rows.values())
    db_session.flush()
    return {"mine": mine, "rows": rows, "alice": alice, "alice_1": alice_1, "bob_1": bob_1}


def test_lists_every_pending_request_once_and_excludes_other_statuses(
    db_session: Session, follow_up_data: dict
) -> None:
    rows = follow_up_data["rows"]
    listed = follow_up_routes.query_follow_up_requests(
        db_session, follow_up_data["mine"].id, "pending_scheduling")

    ids = [item["follow_up_request_id"] for item in listed]
    expected = [str(rows[k].id) for k in ("b1", "a3", "a2", "a1")]  # newest first
    assert ids == expected
    assert len(set(ids)) == len(ids)
    assert {item["status"] for item in listed} == {"pending_scheduling"}
    # Rejected, cancelled, scheduled and another clinician's requests are excluded.
    for key in ("b2", "b3", "b4", "x1"):
        assert str(rows[key].id) not in ids


def test_multiple_requests_for_one_patient_each_appear(
    db_session: Session, follow_up_data: dict
) -> None:
    listed = follow_up_routes.query_follow_up_requests(
        db_session, follow_up_data["mine"].id, "pending_scheduling")
    alice_id = str(follow_up_data["alice"].id)

    alices = [item for item in listed if item["consultation"]["patient"]["id"] == alice_id]
    assert len(alices) == 3
    # Two requests share one consultation; the third is on her second consultation.
    assert sorted(item["consultation"]["consultation_id"] for item in alices) == sorted([
        str(follow_up_data["alice_1"].id), str(follow_up_data["alice_1"].id),
        str(follow_up_data["rows"]["a3"].consultation_id)])


def test_item_shape_matches_what_the_screen_needs(
    db_session: Session, follow_up_data: dict
) -> None:
    item = follow_up_routes.query_follow_up_requests(
        db_session, follow_up_data["mine"].id, "pending_scheduling")[-1]
    a1 = follow_up_data["rows"]["a1"]

    assert item == {
        "follow_up_request_id": str(a1.id),
        "status": "pending_scheduling",
        "follow_up_type": "routine review",
        "clinical_reason": "Synthetic reason 1",
        "requested_interval_value": 2,
        "requested_interval_unit": "weeks",
        "patient_response": "accepted",
        "created_at": a1.created_at.isoformat(),
        "consultation": {
            "consultation_id": str(follow_up_data["alice_1"].id),
            "status": "completed",
            "started_at": T0.isoformat(),
            "patient": consultation_routes.patient_fields(follow_up_data["alice"]),
        },
    }


def test_dashboard_count_matches_the_pending_list(
    db_session: Session, follow_up_data: dict
) -> None:
    clinician_id = follow_up_data["mine"].id
    consultations = consultation_routes.query_consultations(db_session, clinician_id)
    listed = follow_up_routes.query_follow_up_requests(db_session, clinician_id,
                                                       "pending_scheduling")

    total = sum(row["pending_follow_up_count"] for row in consultations)
    assert total == len(listed) == 4
    per_consultation = {row["consultation_id"]: row["pending_follow_up_count"]
                        for row in consultations}
    assert per_consultation[str(follow_up_data["alice_1"].id)] == 2
    # Bob's newest request is rejected, but his earlier pending request still counts.
    bob = per_consultation[str(follow_up_data["bob_1"].id)]
    assert bob == 1
    bob_row = next(r for r in consultations
                   if r["consultation_id"] == str(follow_up_data["bob_1"].id))
    assert bob_row["latest_follow_up_status"] == "scheduled"
