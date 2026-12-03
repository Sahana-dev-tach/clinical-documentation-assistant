"""PostgreSQL checkpointer: a paused workflow survives a backend "restart".

Uses only the separate TEST_DATABASE_URL (skipped when it is not set) and synthetic data.
The restart is simulated by closing the connection pool and rebuilding the graphs with
a brand-new saver, so nothing carries over in memory.
"""

import asyncio
from uuid import uuid4

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.config.settings import Settings
from app.core.dev_identity import ClinicianIdentity
from app.workflows import runner
from app.workflows.checkpointer import libpq_url, open_postgres_checkpointer
from app.workflows.common.state import ReviewDecision
from app.workflows.note.state import StartNoteWorkflowRequest
from tests.synthetic_clinical import CLINICIAN_ID, CONSULTATION_ID, PATIENT_ID, SEGMENTS
from tests.workflow_fakes import FakeService, context

CLINICIAN = ClinicianIdentity(user_id=CLINICIAN_ID)
REQUEST = StartNoteWorkflowRequest(
    patient_id=PATIENT_ID, source_segments=[s.model_dump() for s in SEGMENTS]
)


@pytest.fixture
def test_database_url() -> str:
    url = Settings().test_database_url
    if url is None:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL checkpointer tests.")
    yield url.get_secret_value()
    runner.use_checkpointer(InMemorySaver())
    runner._locks.clear()


def _with_fresh_backend(url: str, scenario):
    """Run ``scenario`` against a newly opened checkpointer, then close it."""
    saver, pool = open_postgres_checkpointer(url)
    try:
        runner.use_checkpointer(saver)
        runner._locks.clear()
        return asyncio.run(scenario()), saver
    finally:
        pool.close()


def test_libpq_url_drops_the_sqlalchemy_driver() -> None:
    url = "postgresql+psycopg://user:p%40ss@localhost:5433/db_test"
    assert libpq_url(url) == "postgresql://user:p%40ss@localhost:5433/db_test"


def test_paused_workflow_is_resumed_after_restart(test_database_url: str) -> None:
    service = FakeService()

    async def start():
        return await runner.start_note_workflow(context(service), CLINICIAN, CONSULTATION_ID, REQUEST)

    paused, _ = _with_fresh_backend(test_database_url, start)
    thread_id = paused["thread_id"]
    assert paused["status"] == "awaiting_review"
    assert thread_id.startswith("note:")
    assert service.writes() == []

    # --- backend restart: new pool, new saver, rebuilt graphs, no in-memory state ---
    async def resume_after_restart():
        restored = await runner.get_workflow(CLINICIAN, thread_id)
        other = ClinicianIdentity(user_id=uuid4())
        with pytest.raises(runner.WorkflowForbiddenError):
            await runner.get_workflow(other, thread_id)
        approve = ReviewDecision(action="approve", review_confirmed=True)
        done = await runner.resume_workflow(context(service), CLINICIAN, thread_id, approve)
        with pytest.raises(runner.WorkflowNotAwaitingReviewError):
            await runner.resume_workflow(context(service), CLINICIAN, thread_id, approve)
        return restored, done

    (restored, done), saver = _with_fresh_backend(test_database_url, resume_after_restart)

    assert restored["status"] == "awaiting_review"
    assert restored["content"] == paused["content"]
    assert done["status"] == "saved"
    assert service.writes() == ["approve_note", "save_note"]  # exactly once

    # Clean up the synthetic test checkpoint.
    saver, pool = open_postgres_checkpointer(test_database_url)
    try:
        saver.delete_thread(thread_id)
    finally:
        pool.close()


def test_unknown_thread_is_not_found(test_database_url: str) -> None:
    async def lookup():
        with pytest.raises(runner.WorkflowNotFoundError):
            await runner.get_workflow(CLINICIAN, f"note:{uuid4()}")
        with pytest.raises(runner.WorkflowNotFoundError):
            await runner.get_workflow(CLINICIAN, "not-a-workflow")

    _with_fresh_backend(test_database_url, lookup)
