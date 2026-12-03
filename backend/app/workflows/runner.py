"""Start, resume, and inspect workflows.

By default checkpoints are kept in memory (``InMemorySaver``): lost on restart, and
clinical text never leaves the process. With ``WORKFLOW_CHECKPOINTER=postgres`` the app
calls ``use_checkpointer`` at startup with a PostgreSQL saver (see checkpointer.py), so
paused workflows can be resumed after a restart.

Thread IDs carry their workflow type (``note:<uuid>``, ``follow_up:<uuid>``), so the
right graph can be found without any in-memory lookup.
"""

import asyncio
import logging
from typing import Any
from uuid import UUID, uuid4

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from sqlalchemy import select

from app.core.dev_identity import ClinicianIdentity
from app.workflows.common.state import ReviewDecision, WorkflowContext, WorkflowType
from app.workflows.follow_up.graph import build_follow_up_graph
from app.workflows.follow_up.state import StartFollowUpWorkflowRequest
from app.workflows.note.graph import build_note_graph
from app.workflows.note.state import StartNoteWorkflowRequest

logger = logging.getLogger(__name__)

GRAPHS: dict[str, Any] = {}
_locks: dict[str, asyncio.Lock] = {}


def use_checkpointer(checkpointer: BaseCheckpointSaver) -> None:
    """(Re)build both graphs with this checkpointer."""
    GRAPHS["note"] = build_note_graph(checkpointer)
    GRAPHS["follow_up"] = build_follow_up_graph(checkpointer)


use_checkpointer(InMemorySaver())

# Fields returned to the doctor. The raw record and source text are not echoed back.
_PUBLIC_FIELDS = (
    "status", "report", "draft", "content", "follow_up", "refusal_code", "error_code",
    "approval_id", "note_id", "version", "follow_up_request_id", "follow_up_request_status",
    "medication_changes", "medication_report", "medication_conflicts", "medication_status",
    "medication_error_code", "medication_result",
)


class WorkflowNotFoundError(LookupError):
    pass


class WorkflowForbiddenError(PermissionError):
    pass


class WorkflowNotAwaitingReviewError(RuntimeError):
    pass


class WorkflowBusyError(RuntimeError):
    pass


class ConsultationNoteLockedError(RuntimeError):
    """The consultation already has a signed note; a new note cannot be drafted."""


class NoteLockUnknownError(RuntimeError):
    """Whether the consultation's note is signed could not be checked."""


def _config(thread_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": thread_id}}


def _graph(thread_id: str):
    workflow_type = thread_id.split(":", 1)[0]
    if workflow_type not in GRAPHS:
        raise WorkflowNotFoundError(thread_id)
    return GRAPHS[workflow_type]


async def _snapshot(thread_id: str, clinician: ClinicianIdentity):
    snapshot = await _graph(thread_id).aget_state(_config(thread_id))
    if not snapshot.values:
        raise WorkflowNotFoundError(thread_id)  # no checkpoint for this thread
    if snapshot.values.get("clinician_user_id") != str(clinician.user_id):
        raise WorkflowForbiddenError(thread_id)
    return snapshot


async def _view(thread_id: str, clinician: ClinicianIdentity) -> dict[str, Any]:
    snapshot = await _snapshot(thread_id, clinician)
    values = snapshot.values
    view: dict[str, Any] = {
        "thread_id": thread_id,
        "workflow_type": values["workflow_type"],
        **{field: values.get(field) for field in _PUBLIC_FIELDS if field in values},
    }
    if snapshot.interrupts:
        view["status"] = "awaiting_review"
    if values["workflow_type"] == "follow_up":
        view["appointment_confirmed"] = False  # a request is never an appointment
    return view


async def _start(
    workflow_type: WorkflowType,
    context: WorkflowContext,
    clinician: ClinicianIdentity,
    consultation_id: UUID,
    initial: dict[str, Any],
) -> dict[str, Any]:
    thread_id = f"{workflow_type}:{uuid4()}"
    state = {
        "workflow_type": workflow_type,
        "clinician_user_id": str(clinician.user_id),
        "consultation_id": str(consultation_id),
        **initial,
    }
    async with _locks.setdefault(thread_id, asyncio.Lock()):
        await GRAPHS[workflow_type].ainvoke(state, _config(thread_id), context=context)
    return await _view(thread_id, clinician)


async def start_note_workflow(
    context: WorkflowContext,
    clinician: ClinicianIdentity,
    consultation_id: UUID,
    request: StartNoteWorkflowRequest,
) -> dict[str, Any]:
    # Checked before generation, so a locked consultation never sends text to the model.
    # The MCP server enforces the same lock when a note is approved and saved.
    try:
        locked = await context.has_signed_note(consultation_id)
    except Exception:  # noqa: BLE001 - fail closed: never draft when the lock is unknown
        logger.error("Could not check whether the consultation's note is signed.")
        raise NoteLockUnknownError(str(consultation_id)) from None
    if locked:
        raise ConsultationNoteLockedError(str(consultation_id))
    return await _start("note", context, clinician, consultation_id, {
        "patient_id": str(request.patient_id),
        "source_segments": [s.model_dump() for s in request.source_segments],
    })


async def start_follow_up_workflow(
    context: WorkflowContext,
    clinician: ClinicianIdentity,
    consultation_id: UUID,
    request: StartFollowUpWorkflowRequest,
) -> dict[str, Any]:
    return await _start("follow_up", context, clinician, consultation_id, {
        "patient_id": str(request.patient_id),
        "source_segments": [s.model_dump() for s in request.source_segments],
        "follow_up": request.follow_up.model_dump(mode="json"),
    })


async def resume_workflow(
    context: WorkflowContext,
    clinician: ClinicianIdentity,
    thread_id: str,
    decision: ReviewDecision,
) -> dict[str, Any]:
    """Resume only the clinician's own paused workflow, one request at a time."""
    await _snapshot(thread_id, clinician)
    lock = _locks.setdefault(thread_id, asyncio.Lock())
    if lock.locked():
        raise WorkflowBusyError(thread_id)
    async with lock:
        snapshot = await _snapshot(thread_id, clinician)
        if not snapshot.interrupts:
            raise WorkflowNotAwaitingReviewError(thread_id)
        await _graph(thread_id).ainvoke(
            Command(resume=decision.model_dump(mode="json")), _config(thread_id), context=context
        )
    return await _view(thread_id, clinician)


async def get_workflow(clinician: ClinicianIdentity, thread_id: str) -> dict[str, Any]:
    return await _view(thread_id, clinician)


async def find_consumed_approval(approval_id: str) -> dict[str, Any] | None:
    """Read-only reconciliation: was this approval consumed by a save/create?"""
    from app.database.connection import get_session_factory
    from app.models import Approval, ClinicalNote

    def query() -> dict[str, Any] | None:
        try:
            with get_session_factory()() as session:
                row = session.execute(
                    select(Approval.clinical_note_id, Approval.follow_up_request_id,
                           ClinicalNote.version)
                    .outerjoin(ClinicalNote, ClinicalNote.id == Approval.clinical_note_id)
                    .where(Approval.id == UUID(approval_id), Approval.consumed_at.is_not(None))
                ).first()
        except Exception:  # noqa: BLE001 - reconciliation is best effort
            logger.warning("Approval reconciliation lookup failed.")
            return None
        if row is None:
            return None
        return {
            # Consumption shares the write transaction, so a consumed approval proves
            # the save happened (medication changes have no single target row).
            "consumed": True,
            "clinical_note_id": str(row[0]) if row[0] else None,
            "follow_up_request_id": str(row[1]) if row[1] else None,
            "version": row[2],
        }

    return await asyncio.to_thread(query)


async def has_signed_note(consultation_id: UUID) -> bool:
    """True when the consultation already has a saved (signed) clinical note.

    Raises on database errors; callers fail closed.
    """
    from app.database.connection import get_session_factory
    from app.models import ClinicalNote

    def query() -> bool:
        with get_session_factory()() as session:
            return session.execute(
                select(ClinicalNote.id).where(ClinicalNote.consultation_id == consultation_id).limit(1)
            ).first() is not None

    return await asyncio.to_thread(query)
