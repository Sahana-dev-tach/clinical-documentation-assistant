"""Step 7: workflow HTTP endpoints with a fake service (no network, no database)."""

from collections.abc import Generator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.workflow_routes import get_workflow_context
from app.core.dev_identity import ClinicianIdentity
from app.main import app
from tests.synthetic_clinical import CLINICIAN_ID, CONSULTATION_ID, PATIENT_ID, SEGMENTS
from tests.workflow_fakes import FakeService, context


@pytest.fixture
def service() -> FakeService:
    return FakeService()


@pytest.fixture
def client(service: FakeService) -> Generator[TestClient, None, None]:
    app.dependency_overrides[get_workflow_context] = lambda: context(service)
    try:
        with TestClient(app) as test_client:
            app.state.clinician_identity = ClinicianIdentity(user_id=CLINICIAN_ID)
            yield test_client
    finally:
        app.dependency_overrides.pop(get_workflow_context, None)
        app.state.clinician_identity = None


def _start(client: TestClient):
    return client.post(
        f"/api/consultations/{CONSULTATION_ID}/workflows/note",
        json={"patient_id": str(PATIENT_ID), "source_segments": [s.model_dump() for s in SEGMENTS]},
    )


def test_start_without_identity_is_401(service: FakeService) -> None:
    app.dependency_overrides[get_workflow_context] = lambda: context(service)
    try:
        with TestClient(app) as test_client:
            response = _start(test_client)
    finally:
        app.dependency_overrides.pop(get_workflow_context, None)

    assert response.status_code == 401
    assert service.calls == []


def test_start_review_and_approve_round_trip(client: TestClient, service: FakeService) -> None:
    started = _start(client)
    assert started.status_code == 200
    thread_id = started.json()["thread_id"]
    assert started.json()["status"] == "awaiting_review"

    status = client.get(f"/api/workflows/{thread_id}")
    assert status.json()["status"] == "awaiting_review"
    assert service.writes() == []

    done = client.post(f"/api/workflows/{thread_id}/resume",
                       json={"action": "approve", "review_confirmed": True})
    assert done.status_code == 200
    assert done.json()["status"] == "saved"
    assert service.writes() == ["approve_note", "save_note"]

    again = client.post(f"/api/workflows/{thread_id}/resume",
                        json={"action": "approve", "review_confirmed": True})
    assert again.status_code == 409


def test_other_clinician_gets_403(client: TestClient, service: FakeService) -> None:
    thread_id = _start(client).json()["thread_id"]
    app.state.clinician_identity = ClinicianIdentity(user_id=uuid4())

    assert client.get(f"/api/workflows/{thread_id}").status_code == 403
    resume = client.post(f"/api/workflows/{thread_id}/resume",
                         json={"action": "approve", "review_confirmed": True})
    assert resume.status_code == 403
    assert service.writes() == []


def test_invalid_decision_is_422_and_unknown_thread_404(client: TestClient) -> None:
    thread_id = _start(client).json()["thread_id"]

    bad = client.post(f"/api/workflows/{thread_id}/resume", json={"action": "approve_all"})
    edit_without_draft = client.post(f"/api/workflows/{thread_id}/resume", json={"action": "edit"})
    missing = client.get("/api/workflows/does-not-exist")

    assert bad.status_code == 422
    assert edit_without_draft.status_code == 422
    assert missing.status_code == 404


def test_follow_up_start_is_separate_and_never_confirmed(client: TestClient, service: FakeService) -> None:
    response = client.post(
        f"/api/consultations/{CONSULTATION_ID}/workflows/follow-up",
        json={
            "patient_id": str(PATIENT_ID),
            "source_segments": [s.model_dump() for s in SEGMENTS],
            "follow_up": {
                "follow_up_type": "Cough review", "requested_interval_value": 2,
                "requested_interval_unit": "weeks", "clinical_reason": "Review cough",
                "patient_response": "accepted", "provenance": "ai_generated",
                "evidence": [{"source_id": "s4", "quote": "review in 2 weeks if the cough persists"}],
            },
        },
    )

    assert response.status_code == 200
    assert response.json()["workflow_type"] == "follow_up"
    assert response.json()["appointment_confirmed"] is False


def test_start_on_signed_consultation_is_409_note_locked(service: FakeService) -> None:
    app.dependency_overrides[get_workflow_context] = lambda: context(service, signed=True)
    try:
        with TestClient(app) as test_client:
            app.state.clinician_identity = ClinicianIdentity(user_id=CLINICIAN_ID)
            response = _start(test_client)
    finally:
        app.dependency_overrides.pop(get_workflow_context, None)
        app.state.clinician_identity = None

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "note_locked"
    assert service.calls == []
