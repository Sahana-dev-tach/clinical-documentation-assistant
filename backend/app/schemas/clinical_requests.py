"""Request bodies for clinical-note and follow-up validation and approval."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool

from app.schemas.clinical_context import SourceSegment
from app.schemas.clinical_note import FollowUpDraft, NoteDraft


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoteValidationRequest(_Strict):
    patient_id: UUID
    draft: NoteDraft
    source_segments: tuple[SourceSegment, ...] = Field(max_length=200)


class NoteApprovalRequest(NoteValidationRequest):
    review_confirmed: StrictBool
    acknowledged_finding_ids: tuple[str, ...] = Field(default=(), max_length=200)


class FollowUpValidationRequest(_Strict):
    patient_id: UUID
    follow_up: FollowUpDraft
    source_segments: tuple[SourceSegment, ...] = Field(max_length=200)


class FollowUpApprovalRequest(FollowUpValidationRequest):
    review_confirmed: StrictBool
    acknowledged_finding_ids: tuple[str, ...] = Field(default=(), max_length=200)


class FollowUpNotNeededRequest(BaseModel):
    """The clinician's decision that the note's follow-up plan needs no request."""

    model_config = ConfigDict(extra="forbid")

    patient_id: UUID
    reason: Literal["arranged_elsewhere", "plan_changed", "patient_declined"]
