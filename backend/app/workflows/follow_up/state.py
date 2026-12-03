"""State and start request for the follow-up request workflow."""

from typing import Any

from app.schemas.clinical_note import FollowUpDraft
from app.workflows.common.state import BaseWorkflowState, StartWorkflowRequest


class FollowUpState(BaseWorkflowState, total=False):
    follow_up: dict[str, Any]   # FollowUpDraft JSON, supplied by the clinician
    follow_up_request_id: str | None
    # Status the MCP server gave the created request (normally "pending_scheduling").
    # None when it could not be read back, e.g. after a save was reconciled.
    follow_up_request_status: str | None


class StartFollowUpWorkflowRequest(StartWorkflowRequest):
    follow_up: FollowUpDraft
