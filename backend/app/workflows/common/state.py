"""State and inputs shared by the note and follow-up workflows.

The state is a plain dictionary of JSON-friendly values so LangGraph can checkpoint it.
Each workflow extends ``BaseWorkflowState`` with only its own fields. Non-serialisable
helpers (the MCP-backed service) travel in ``WorkflowContext`` and are never checkpointed.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal, TypedDict
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from app.schemas.clinical_context import SourceSegment
from app.services.clinical_documentation import ClinicalDocumentationService

WorkflowType = Literal["note", "follow_up"]
WorkflowStatus = Literal[
    "running",
    "awaiting_review",
    "blocked",
    "rejected",
    "saved",
    "failed",
    "save_unconfirmed",
]
FINISHED_STATUSES = frozenset({"blocked", "rejected", "saved", "failed", "save_unconfirmed"})


class BaseWorkflowState(TypedDict, total=False):
    # Set when the workflow starts.
    workflow_type: WorkflowType
    clinician_user_id: str
    patient_id: str
    consultation_id: str
    source_segments: list[dict[str, Any]]
    # Filled in by nodes.
    record: dict[str, Any]
    report: dict[str, Any]           # GuardrailReport JSON (codes only)
    review: dict[str, Any] | None    # the doctor's latest decision
    refusal_code: str | None         # why the last decision could not proceed
    approval_id: str | None
    status: WorkflowStatus
    error_code: str | None


class ReviewDecision(BaseModel):
    """The doctor's reply when a workflow is paused for review.

    ``review_confirmed`` only ever comes from this request; no node sets it.
    """

    model_config = ConfigDict(extra="forbid")

    action: Literal["approve", "edit", "reject"]
    review_confirmed: StrictBool = False
    acknowledged_finding_ids: tuple[str, ...] = Field(default=(), max_length=200)
    draft: dict[str, Any] | None = None       # edited NoteDraft (note workflow)
    follow_up: dict[str, Any] | None = None   # edited FollowUpDraft (follow-up workflow)
    # Note workflow only: the edited medication changes (removing an item rejects it),
    # and the separate confirmation and acknowledgements for the medication changes.
    medication_changes: list[dict[str, Any]] | None = Field(default=None, max_length=20)
    medications_confirmed: StrictBool = False
    acknowledged_medication_finding_ids: tuple[str, ...] = Field(default=(), max_length=200)

    @model_validator(mode="after")
    def _edit_carries_content(self) -> "ReviewDecision":
        edited = (self.draft is not None or self.follow_up is not None
                  or self.medication_changes is not None)
        if self.action == "edit" and not edited:
            raise ValueError("an edit must include the edited draft, follow_up, or medication_changes")
        if self.action != "edit" and edited:
            raise ValueError("only an edit may include draft or follow_up content")
        return self


class StartWorkflowRequest(BaseModel):
    """Fields every workflow needs to start."""

    model_config = ConfigDict(extra="forbid")

    patient_id: UUID
    source_segments: tuple[SourceSegment, ...] = Field(max_length=200)


ApprovalLookup = Callable[[str], Awaitable[dict[str, Any] | None]]
NoteLockLookup = Callable[[UUID], Awaitable[bool]]


@dataclass(frozen=True)
class WorkflowContext:
    """Runtime helpers passed to every node; never checkpointed."""

    service: ClinicalDocumentationService
    # Reads an approval row to learn whether a save/create really happened.
    find_consumed_approval: ApprovalLookup
    # True when the consultation already has a signed note, which is locked. Raises if
    # the answer is unknown (database unreachable).
    has_signed_note: NoteLockLookup
