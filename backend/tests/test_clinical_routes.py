"""Steps 8 and 10: clinical endpoints with a stubbed MCP client (no network, no DB)."""

from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api.mcp_routes import get_mcp_client
from app.core.dev_identity import ClinicianIdentity
from app.main import app
from app.mcp_client.client import MCPToolExecutionError
from tests.synthetic_clinical import (
    CLINICIAN_ID,
    CONSULTATION_ID,
    PATIENT_ID,
    SEGMENTS,
    record,
    supported_draft,
)

KNOWN_ALLERGY = {"status": "known_allergy", "substance": "Synthetic substance",
                 "reaction": None, "severity": None}
WRITE_TOOLS = {"approve_clinical_note", "save_clinical_note",
               "approve_follow_up_request", "create_follow_up_request"}


class StubMCP:
    def __init__(self, patient_record: dict | None = None, deny: bool = False) -> None:
        self.record = patient_record or record()
        self.deny = deny
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((name, arguments))
        if name == "get_patient_record":
            if self.deny:
                raise MCPToolExecutionError("synthetic denial")
            return self.record
        if name.startswith("approve_"):
            return {"status": "approved", "approval_id": "approval-1"}
        if name == "save_clinical_note":
            return {"status": "saved", "note_id": "note-1", "version": 1, "approval_consumed": True}
        return {"status": "pending_scheduling", "request_id": "request-1",
                "appointment_confirmed": False}

    def names(self) -> list[str]:
        return [name for name, _ in self.calls]


@pytest.fixture
def stub() -> StubMCP:
    return StubMCP()


@pytest.fixture
def client(stub: StubMCP) -> Generator[TestClient, None, None]:
    app.dependency_overrides[get_mcp_client] = lambda: stub
    try:
        with TestClient(app) as test_client:
            app.state.clinician_identity = ClinicianIdentity(user_id=CLINICIAN_ID)
            yield test_client
    finally:
        app.dependency_overrides.pop(get_mcp_client, None)
        app.state.clinician_identity = None


def _note_body(**extra: Any) -> dict[str, Any]:
    return {
        "patient_id": str(PATIENT_ID),
        "draft": supported_draft().model_dump(mode="json"),
        "source_segments": [s.model_dump() for s in SEGMENTS],
        **extra,
    }


def _url(path: str) -> str:
    return f"/api/consultations/{CONSULTATION_ID}/{path}"


def test_identity_disabled_returns_401(stub: StubMCP) -> None:
    app.dependency_overrides[get_mcp_client] = lambda: stub
    try:
        with TestClient(app) as test_client:
            response = test_client.post(_url("clinical-note/validate"), json=_note_body())
    finally:
        app.dependency_overrides.pop(get_mcp_client, None)

    assert response.status_code == 401
    assert stub.calls == []


def test_validate_reads_record_as_clinician_and_writes_nothing(client: TestClient, stub: StubMCP) -> None:
    response = client.post(_url("clinical-note/validate"), json=_note_body())

    assert response.status_code == 200
    assert response.json()["report"]["decision"] == "pass"
    assert stub.calls == [("get_patient_record", {
        "patient_id": str(PATIENT_ID),
        "consultation_id": str(CONSULTATION_ID),
        "requesting_user_id": str(CLINICIAN_ID),
    })]


def test_approve_sends_identical_rendered_content_to_approve_and_save(
    client: TestClient, stub: StubMCP
) -> None:
    response = client.post(_url("clinical-note/approve"), json=_note_body(review_confirmed=True))

    assert response.status_code == 200
    assert response.json() == {"status": "saved", "note_id": "note-1", "version": 1,
                               "approval_id": "approval-1"}
    assert stub.names() == ["get_patient_record", "approve_clinical_note", "save_clinical_note"]
    approve_args, save_args = stub.calls[1][1], stub.calls[2][1]
    assert approve_args["content"] == save_args["content"]
    assert approve_args["approving_user_id"] == str(CLINICIAN_ID)
    assert approve_args["review_confirmed"] is True
    assert save_args["approval_id"] == "approval-1"


def test_blocking_findings_prevent_any_write(client: TestClient, stub: StubMCP) -> None:
    body = _note_body(review_confirmed=True)
    body["draft"]["allergies"] = {"status": "documented", "statements": [
        {"kind": "absence", "category": "allergies", "provenance": "ai_generated"}]}

    response = client.post(_url("clinical-note/approve"), json=body)

    assert response.status_code == 409
    assert response.json()["detail"]["refusal_code"] == "BLOCKING_FINDINGS"
    assert not WRITE_TOOLS & set(stub.names())


def test_review_findings_need_exact_acknowledgement(client: TestClient, stub: StubMCP) -> None:
    stub.record = record(allergies=[KNOWN_ALLERGY])
    validated = client.post(_url("clinical-note/validate"), json=_note_body()).json()["report"]
    review_ids = [f["id"] for f in validated["findings"] if f["severity"] == "needs_review"]
    assert validated["decision"] == "needs_review" and review_ids

    refused = client.post(_url("clinical-note/approve"), json=_note_body(review_confirmed=True))
    assert refused.status_code == 409
    assert refused.json()["detail"]["refusal_code"] == "ACKNOWLEDGEMENT_MISMATCH"
    assert not WRITE_TOOLS & set(stub.names())

    accepted = client.post(_url("clinical-note/approve"), json=_note_body(
        review_confirmed=True, acknowledged_finding_ids=review_ids))
    assert accepted.status_code == 200


def test_unconfirmed_review_is_refused(client: TestClient, stub: StubMCP) -> None:
    response = client.post(_url("clinical-note/approve"), json=_note_body(review_confirmed=False))

    assert response.status_code == 409
    assert response.json()["detail"]["refusal_code"] == "REVIEW_NOT_CONFIRMED"
    assert not WRITE_TOOLS & set(stub.names())


def test_record_access_denied_returns_403_without_writes(client: TestClient, stub: StubMCP) -> None:
    stub.deny = True

    response = client.post(_url("clinical-note/approve"), json=_note_body(review_confirmed=True))

    assert response.status_code == 403
    assert stub.names() == ["get_patient_record"]


def test_invalid_body_is_rejected_before_mcp(client: TestClient, stub: StubMCP) -> None:
    body = _note_body(review_confirmed="yes")

    assert client.post(_url("clinical-note/approve"), json=body).status_code == 422
    assert stub.calls == []


def _follow_up_body(**extra: Any) -> dict[str, Any]:
    return {
        "patient_id": str(PATIENT_ID),
        "source_segments": [s.model_dump() for s in SEGMENTS],
        "follow_up": {
            "follow_up_type": "Cough review",
            "requested_interval_value": 2,
            "requested_interval_unit": "weeks",
            "clinical_reason": "Review cough",
            "patient_response": "accepted",
            "provenance": "ai_generated",
            "evidence": [{"source_id": "s4", "quote": "review in 2 weeks if the cough persists"}],
        },
        **extra,
    }


def test_follow_up_uses_only_follow_up_tools_and_is_never_confirmed(
    client: TestClient, stub: StubMCP
) -> None:
    response = client.post(_url("follow-up-request/approve"), json=_follow_up_body(review_confirmed=True))

    assert response.status_code == 200
    assert response.json() == {"status": "pending_scheduling", "follow_up_request_id": "request-1",
                               "appointment_confirmed": False, "approval_id": "approval-1"}
    assert stub.names() == ["get_patient_record", "approve_follow_up_request",
                            "create_follow_up_request"]


def test_booked_follow_up_is_refused(client: TestClient, stub: StubMCP) -> None:
    body = _follow_up_body(review_confirmed=True)
    body["follow_up"]["clinical_reason"] = "Appointment booked to review cough"

    response = client.post(_url("follow-up-request/approve"), json=body)

    assert response.status_code == 409
    assert not WRITE_TOOLS & set(stub.names())


# ---- patient record (doctor dashboard) -------------------------------------------------

def test_patient_record_is_read_through_mcp_with_the_clinicians_identity(
    client: TestClient, stub: StubMCP
) -> None:
    response = client.get(f"/api/consultations/{CONSULTATION_ID}/patient-record",
                          params={"patient_id": str(PATIENT_ID)})

    assert response.status_code == 200
    assert response.json() == stub.record
    assert stub.calls == [("get_patient_record", {
        "patient_id": str(PATIENT_ID),
        "consultation_id": str(CONSULTATION_ID),
        "requesting_user_id": str(CLINICIAN_ID),
    })]
    assert not set(stub.names()) & WRITE_TOOLS


def test_patient_record_denied_by_mcp_is_403(stub: StubMCP) -> None:
    stub.deny = True
    app.dependency_overrides[get_mcp_client] = lambda: stub
    try:
        with TestClient(app) as test_client:
            app.state.clinician_identity = ClinicianIdentity(user_id=CLINICIAN_ID)
            response = test_client.get(f"/api/consultations/{CONSULTATION_ID}/patient-record",
                                       params={"patient_id": str(PATIENT_ID)})
    finally:
        app.dependency_overrides.pop(get_mcp_client, None)
        app.state.clinician_identity = None

    assert response.status_code == 403


def test_patient_record_needs_identity_and_patient_id(stub: StubMCP) -> None:
    app.dependency_overrides[get_mcp_client] = lambda: stub
    try:
        with TestClient(app) as test_client:
            no_identity = test_client.get(f"/api/consultations/{CONSULTATION_ID}/patient-record",
                                          params={"patient_id": str(PATIENT_ID)})
            app.state.clinician_identity = ClinicianIdentity(user_id=CLINICIAN_ID)
            no_patient = test_client.get(f"/api/consultations/{CONSULTATION_ID}/patient-record")
    finally:
        app.dependency_overrides.pop(get_mcp_client, None)
        app.state.clinician_identity = None

    assert no_identity.status_code == 401
    assert no_patient.status_code == 422
    assert stub.calls == []


def test_follow_up_not_needed_is_sent_to_mcp_with_the_clinician(client: TestClient, stub: StubMCP) -> None:
    response = client.post(f"/api/consultations/{CONSULTATION_ID}/follow-up-not-needed",
                           json={"patient_id": str(PATIENT_ID), "reason": "arranged_elsewhere"})

    assert response.status_code == 200
    assert stub.calls == [("record_follow_up_not_needed", {
        "patient_id": str(PATIENT_ID), "consultation_id": str(CONSULTATION_ID),
        "clinician_user_id": str(CLINICIAN_ID), "reason": "arranged_elsewhere",
    })]


def test_follow_up_not_needed_accepts_fixed_reason_codes_only(client: TestClient, stub: StubMCP) -> None:
    response = client.post(f"/api/consultations/{CONSULTATION_ID}/follow-up-not-needed",
                           json={"patient_id": str(PATIENT_ID), "reason": "free text from the doctor"})

    assert response.status_code == 422
    assert stub.calls == []
