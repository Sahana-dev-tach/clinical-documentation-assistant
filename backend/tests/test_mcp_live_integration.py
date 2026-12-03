"""Opt-in integration test against a separately running local MCP server."""

import os
from datetime import date, datetime, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, insert
from sqlalchemy.engine import Engine

from app.main import app
from app.config.settings import Settings
from app.mcp_client import MCPClientService
from app.models.consultation import Consultation
from app.models.patient import Patient
from app.models.user import User

pytestmark = pytest.mark.skipif(
    os.getenv("MCP_INTEGRATION_TESTS") != "1",
    reason="Set MCP_INTEGRATION_TESTS=1 to use the local MCP server.",
)


def test_fastapi_dev_routes_reach_live_mcp_server() -> None:
    with TestClient(app) as test_client:
        status = test_client.get("/api/dev/mcp/status")
        tools = test_client.get("/api/dev/mcp/tools")
        health = test_client.post("/api/dev/mcp/health-check")

    assert status.status_code == 200
    assert status.json()["status"] == "connected"
    assert status.json()["tool_count"] == 9
    assert tools.status_code == 200
    assert {tool["name"] for tool in tools.json()["tools"]} == {
        "health_check",
        "get_patient_record",
        "save_clinical_note",
        "create_follow_up_request",
        "record_audit_event",
        "approve_clinical_note",
        "approve_follow_up_request",
        "approve_medication_changes",
        "save_medication_changes",
    }
    assert health.status_code == 200
    assert health.json()["status"] == "ok"


@pytest.mark.anyio
async def test_discovers_tools_and_reads_synthetic_patient_from_postgres(
    database_engine: Engine,
) -> None:
    settings = Settings()
    if settings.mcp_server_url is None:
        pytest.skip("Set MCP_SERVER_URL to the local Streamable HTTP endpoint.")

    patient_id, clinician_id, consultation_id = uuid4(), uuid4(), uuid4()
    patient_reference = f"SYNTHETIC-MCP-CLIENT-{uuid4().hex}"
    with database_engine.begin() as connection:
        connection.execute(
            insert(Patient.__table__).values(
                id=patient_id,
                reference_code=patient_reference,
                given_name="Fictional",
                family_name="Integration Patient",
                date_of_birth=date(2000, 1, 2),
            )
        )
        connection.execute(
            insert(User.__table__).values(
                id=clinician_id,
                email=f"synthetic-{uuid4().hex}@example.invalid",
                display_name="Fictional Integration Clinician",
            )
        )
        connection.execute(
            insert(Consultation.__table__).values(
                id=consultation_id,
                patient_id=patient_id,
                clinician_id=clinician_id,
                started_at=datetime.now(timezone.utc),
                status="completed",
            )
        )

    client = MCPClientService(
        str(settings.mcp_server_url),
        timeout_seconds=settings.mcp_client_timeout_seconds,
    )
    try:
        await client.start()
        tools = await client.list_tools()
        tool_names = {tool["name"] for tool in tools}
        assert tool_names == {
            "health_check",
            "get_patient_record",
            "save_clinical_note",
            "create_follow_up_request",
            "record_audit_event",
            "approve_clinical_note",
            "approve_follow_up_request",
            "approve_medication_changes",
            "save_medication_changes",
        }

        health = await client.call_tool("health_check", {})
        assert health["status"] == "ok"

        patient_record = await client.call_tool(
            "get_patient_record",
            {
                "patient_id": str(patient_id),
                "consultation_id": str(consultation_id),
                "requesting_user_id": str(clinician_id),
            },
        )
        assert patient_record["patient"] == {
            "id": str(patient_id),
            "reference_code": patient_reference,
            "given_name": "Fictional",
            "family_name": "Integration Patient",
            "date_of_birth": "2000-01-02",
        }
    finally:
        await client.close()
        with database_engine.begin() as connection:
            connection.execute(
                delete(Consultation.__table__).where(Consultation.id == consultation_id)
            )
            connection.execute(delete(User.__table__).where(User.id == clinician_id))
            connection.execute(
                delete(Patient.__table__).where(Patient.id == patient_id)
            )


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.mark.anyio
async def test_note_workflow_saves_after_doctor_approval_on_live_mcp(
    database_engine: Engine,
) -> None:
    """Start -> pause -> doctor approves -> real approve + save on the test database."""
    from app.core.dev_identity import ClinicianIdentity
    from app.models.approval import Approval
    from app.models.audit_event import AuditEvent
    from app.models.clinical_note import ClinicalNote
    from app.services.clinical_documentation import ClinicalDocumentationService
    from app.workflows import runner
    from app.workflows.common.state import ReviewDecision, WorkflowContext
    from app.workflows.note.state import StartNoteWorkflowRequest

    settings = Settings()
    if settings.mcp_server_url is None:
        pytest.skip("Set MCP_SERVER_URL to the local Streamable HTTP endpoint.")

    patient_id, clinician_id, consultation_id = uuid4(), uuid4(), uuid4()
    with database_engine.begin() as connection:
        connection.execute(insert(Patient.__table__).values(
            id=patient_id, reference_code=f"SYNTHETIC-WORKFLOW-{uuid4().hex}",
            given_name="Fictional", family_name="Workflow Patient", date_of_birth=date(2001, 2, 3)))
        connection.execute(insert(User.__table__).values(
            id=clinician_id, email=f"synthetic-{uuid4().hex}@example.invalid",
            display_name="Fictional Workflow Clinician"))
        connection.execute(insert(Consultation.__table__).values(
            id=consultation_id, patient_id=patient_id, clinician_id=clinician_id,
            started_at=datetime.now(timezone.utc), status="completed"))

    client = MCPClientService(str(settings.mcp_server_url),
                              timeout_seconds=settings.mcp_client_timeout_seconds)

    async def lookup(approval_id: str):
        return None

    async def has_signed_note(consultation_id) -> bool:
        return False  # the live MCP server still enforces the lock itself

    context = WorkflowContext(service=ClinicalDocumentationService(client),
                              find_consumed_approval=lookup, has_signed_note=has_signed_note)
    clinician = ClinicianIdentity(user_id=clinician_id)
    try:
        await client.start()
        paused = await runner.start_note_workflow(
            context, clinician, consultation_id,
            StartNoteWorkflowRequest(patient_id=patient_id, source_segments=[
                {"id": "s1", "text": "Fictional patient reports a mild synthetic cough."}]))
        assert paused["status"] == "awaiting_review"

        done = await runner.resume_workflow(
            context, clinician, paused["thread_id"],
            ReviewDecision(action="approve", review_confirmed=True))
        assert done["status"] == "saved"
        assert done["version"] == 1
    finally:
        await client.close()
        with database_engine.begin() as connection:
            connection.execute(delete(Approval.__table__).where(
                Approval.consultation_id == consultation_id))
            connection.execute(delete(ClinicalNote.__table__).where(
                ClinicalNote.consultation_id == consultation_id))
            connection.execute(delete(AuditEvent.__table__).where(
                AuditEvent.record_id == consultation_id))
            connection.execute(delete(Consultation.__table__).where(
                Consultation.id == consultation_id))
            connection.execute(delete(User.__table__).where(User.id == clinician_id))
            connection.execute(delete(Patient.__table__).where(Patient.id == patient_id))
