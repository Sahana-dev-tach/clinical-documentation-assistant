"""A fake ClinicalDocumentationService for offline workflow tests (synthetic data only)."""

from typing import Any

from app.workflows.common.state import WorkflowContext
from tests.synthetic_clinical import record

WRITE_CALLS = {"approve_note", "save_note", "approve_follow_up", "create_follow_up",
               "approve_medications", "save_medications"}


class FakeService:
    def __init__(self, patient_record: dict[str, Any] | None = None) -> None:
        self.record = patient_record or record()
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        # method name -> list of exceptions to raise on successive calls (None = succeed)
        self.failures: dict[str, list[BaseException | None]] = {}

    async def _call(self, name: str, *args: Any) -> None:
        self.calls.append((name, args))
        queue = self.failures.get(name)
        if queue:
            error = queue.pop(0)
            if error is not None:
                raise error

    def names(self) -> list[str]:
        return [name for name, _ in self.calls]

    def writes(self) -> list[str]:
        return [name for name in self.names() if name in WRITE_CALLS]

    def audit_actions(self) -> list[str]:
        return [args[0] for name, args in self.calls if name == "record_workflow_event"]

    async def get_record(self, clinician, patient_id, consultation_id):
        await self._call("get_record", clinician, patient_id, consultation_id)
        return self.record

    async def approve_note(self, clinician, patient_id, consultation_id, content):
        await self._call("approve_note", clinician, patient_id, consultation_id, content)
        return {"status": "approved", "approval_id": "approval-1"}

    async def save_note(self, patient_id, consultation_id, approval_id, content):
        await self._call("save_note", patient_id, consultation_id, approval_id, content)
        return {"status": "saved", "note_id": "note-1", "version": 1}

    async def approve_follow_up(self, clinician, patient_id, consultation_id, draft):
        await self._call("approve_follow_up", clinician, patient_id, consultation_id, draft)
        return {"status": "approved", "approval_id": "approval-2"}

    async def create_follow_up(self, patient_id, consultation_id, draft, approval_id):
        await self._call("create_follow_up", patient_id, consultation_id, draft, approval_id)
        return {"status": "pending_scheduling", "request_id": "request-1"}

    async def approve_medication_changes(self, clinician, patient_id, consultation_id, changes):
        await self._call("approve_medications", clinician, patient_id, consultation_id, changes)
        return {"status": "approved", "approval_id": "approval-3"}

    async def save_medication_changes(self, patient_id, consultation_id, approval_id, changes):
        await self._call("save_medications", patient_id, consultation_id, approval_id, changes)
        return {"status": "saved", "created_medication_ids": ["med-1"], "ended_medication_ids": []}

    async def record_workflow_event(self, action, consultation_id, workflow_type):
        await self._call("record_workflow_event", action, consultation_id, workflow_type)


def context(
    service: FakeService, consumed: dict[str, Any] | None = None, *, signed: bool = False
) -> WorkflowContext:
    """``signed=True`` makes the consultation look locked (it already has a signed note)."""
    async def lookup(approval_id: str) -> dict[str, Any] | None:
        return consumed

    async def has_signed_note(consultation_id) -> bool:
        return signed

    return WorkflowContext(  # type: ignore[arg-type]
        service=service, find_consumed_approval=lookup, has_signed_note=has_signed_note
    )
