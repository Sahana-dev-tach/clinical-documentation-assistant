"""Step 8: a full workflow run is traced, but no clinical content is uploaded."""

import asyncio
from collections.abc import Generator

import langsmith
import pytest

from app.core.dev_identity import ClinicianIdentity
from app.core.tracing import build_langsmith_client, configure_tracing
from app.workflows import runner
from app.workflows.common.state import ReviewDecision
from app.workflows.note.state import StartNoteWorkflowRequest
from tests.synthetic_clinical import CLINICIAN_ID, CONSULTATION_ID, PATIENT_ID, SEGMENTS, record
from tests.test_tracing import RecordingSession, _settings
from tests.workflow_fakes import FakeService, context

KNOWN = {"status": "known_allergy", "substance": "Synthetic substance", "reaction": "rash",
         "severity": None}
MARKERS = [
    *(s.text for s in SEGMENTS),
    "dry cough", "crackles", "amoxicillin", "pneumonia", "Pneumonia",
    "Synthetic substance", "Fictional", "Guardrail Patient", "SYNTHETIC-GUARDRAIL-001",
    "1980-01-01", str(PATIENT_ID), str(CLINICIAN_ID),
]


@pytest.fixture
def recording_session() -> Generator[RecordingSession, None, None]:
    session = RecordingSession()
    configure_tracing(_settings(), client=build_langsmith_client(
        _settings(), session=session, auto_batch_tracing=False))
    yield session
    langsmith.configure(client=None, enabled=False, project_name=None, tags=None, metadata=None)


def test_full_workflow_trace_contains_structure_but_no_clinical_content(
    recording_session: RecordingSession,
) -> None:
    service = FakeService(record(allergies=[KNOWN]))

    async def scenario():
        ctx = context(service)
        request = StartNoteWorkflowRequest(
            patient_id=PATIENT_ID, source_segments=[s.model_dump() for s in SEGMENTS])
        paused = await runner.start_note_workflow(
            ctx, ClinicianIdentity(user_id=CLINICIAN_ID), CONSULTATION_ID, request)
        return await runner.resume_workflow(
            ctx, ClinicianIdentity(user_id=CLINICIAN_ID), paused["thread_id"],
            ReviewDecision(action="approve", review_confirmed=True))

    assert asyncio.run(scenario())["status"] == "saved"

    uploaded = recording_session.uploaded_text()
    assert "doctor_review" in uploaded            # graph nodes are traced
    assert "guardrails.clinical_note" in uploaded  # guardrail run nested in the graph
    leaked = [marker for marker in MARKERS if marker in uploaded]
    assert leaked == []
