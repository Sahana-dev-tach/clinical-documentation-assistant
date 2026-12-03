"""Orchestrate record retrieval, guardrails, approval, and saving through MCP.

The MCP server remains the authoritative gate: it re-validates content, binds the
approval to the content hash, and consumes it on save. The small public operations
here are shared by the Milestone 7 endpoints and the Milestone 8 workflows.
"""

from typing import Any
from uuid import UUID

from app.core.dev_identity import ClinicianIdentity
from app.guardrails.approval_gate import check_approval
from app.guardrails.pipeline import (
    NoteGuardrailOutcome,
    run_follow_up_guardrails,
    run_note_guardrails,
)
from app.guardrails.result import GuardrailReport
from app.mcp_client.client import MCPClientService, MCPToolExecutionError
from app.schemas.clinical_note import FollowUpDraft
from app.schemas.clinical_requests import (
    FollowUpApprovalRequest,
    FollowUpValidationRequest,
    NoteApprovalRequest,
    NoteValidationRequest,
)

WORKFLOW_EVENT_OUTCOMES = {
    "workflow.started": "success",
    "workflow.blocked": "failure",
    "workflow.rejected": "failure",
    "workflow.medication_rejected": "success",
}

MEDICATION_PAYLOAD_FIELDS = ("name", "strength", "dose", "route", "frequency", "duration",
                             "start_date", "end_date")


def medication_changes_payload(
    changes: list[dict[str, Any]], record: dict[str, Any]
) -> list[dict[str, Any]]:
    """The exact batch sent to the MCP approve and save tools (persisted actions only).

    A change or discontinuation is linked to the record row it targets: the
    ``record.medications.N`` source ID is the row's position in the record the
    workflow read, which carries the row's database ID.
    """
    rows = record["current_medications"]["items"]
    payload = []
    for change in changes:
        if change["action"] not in ("new", "change", "discontinue"):
            continue  # "existing" confirms the record; nothing is written
        medication_id = None
        if change["action"] != "new":
            index = int(change["record_source_id"].rsplit(".", 1)[1])
            medication_id = rows[index]["id"]
        item = {"action": change["action"], "medication_id": medication_id}
        item.update({field: change.get(field) for field in MEDICATION_PAYLOAD_FIELDS})
        if change["action"] == "discontinue":
            item.update({field: None for field in ("strength", "dose", "route", "frequency",
                                                   "duration", "start_date")})
        payload.append(item)
    return payload


class RecordUnavailableError(Exception):
    """The record is missing or this clinician may not read it for this consultation."""


class ClinicalDocumentationService:
    def __init__(self, mcp: MCPClientService) -> None:
        self._mcp = mcp

    # ---- single operations (reused by the workflows) ---------------------------------

    async def get_record(
        self, clinician: ClinicianIdentity, patient_id: UUID, consultation_id: UUID
    ) -> dict[str, Any]:
        """Audited, consultation-scoped read; access is enforced by the MCP server."""
        try:
            return await self._mcp.call_tool(
                "get_patient_record",
                {
                    "patient_id": str(patient_id),
                    "consultation_id": str(consultation_id),
                    "requesting_user_id": str(clinician.user_id),
                },
            )
        except MCPToolExecutionError:
            raise RecordUnavailableError() from None

    async def approve_note(
        self,
        clinician: ClinicianIdentity,
        patient_id: UUID,
        consultation_id: UUID,
        content: dict[str, str],
    ) -> dict[str, Any]:
        """Record the clinician's approval of exact content.

        Call only after ``check_approval`` passed on the clinician's own confirmation.
        """
        return await self._mcp.call_tool(
            "approve_clinical_note",
            {
                "patient_id": str(patient_id),
                "consultation_id": str(consultation_id),
                "approving_user_id": str(clinician.user_id),
                "content": content,
                "review_confirmed": True,
            },
        )

    async def record_follow_up_not_needed(
        self, clinician: ClinicianIdentity, patient_id: UUID, consultation_id: UUID, reason: str
    ) -> dict[str, Any]:
        """Record that the signed note's follow-up plan needs no request (MCP checks it)."""
        return await self._mcp.call_tool(
            "record_follow_up_not_needed",
            {
                "patient_id": str(patient_id),
                "consultation_id": str(consultation_id),
                "clinician_user_id": str(clinician.user_id),
                "reason": reason,
            },
        )

    async def save_note(
        self, patient_id: UUID, consultation_id: UUID, approval_id: str, content: dict[str, str]
    ) -> dict[str, Any]:
        return await self._mcp.call_tool(
            "save_clinical_note",
            {
                "patient_id": str(patient_id),
                "consultation_id": str(consultation_id),
                "approval_id": approval_id,
                "content": content,
            },
        )

    @staticmethod
    def _follow_up_fields(
        patient_id: UUID, consultation_id: UUID, draft: FollowUpDraft
    ) -> dict[str, Any]:
        return {
            "patient_id": str(patient_id),
            "consultation_id": str(consultation_id),
            "follow_up_type": draft.follow_up_type,
            "requested_interval_value": draft.requested_interval_value,
            "requested_interval_unit": draft.requested_interval_unit,
            "clinical_reason": draft.clinical_reason,
            "patient_response": draft.patient_response,
        }

    async def approve_follow_up(
        self,
        clinician: ClinicianIdentity,
        patient_id: UUID,
        consultation_id: UUID,
        draft: FollowUpDraft,
    ) -> dict[str, Any]:
        return await self._mcp.call_tool(
            "approve_follow_up_request",
            {
                **self._follow_up_fields(patient_id, consultation_id, draft),
                "approving_user_id": str(clinician.user_id),
                "review_confirmed": True,
            },
        )

    async def create_follow_up(
        self, patient_id: UUID, consultation_id: UUID, draft: FollowUpDraft, approval_id: str
    ) -> dict[str, Any]:
        return await self._mcp.call_tool(
            "create_follow_up_request",
            {
                **self._follow_up_fields(patient_id, consultation_id, draft),
                "approval_id": approval_id,
            },
        )

    async def approve_medication_changes(
        self,
        clinician: ClinicianIdentity,
        patient_id: UUID,
        consultation_id: UUID,
        changes: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Record the clinician's approval of this exact batch (after check_approval)."""
        return await self._mcp.call_tool(
            "approve_medication_changes",
            {
                "patient_id": str(patient_id),
                "consultation_id": str(consultation_id),
                "approving_user_id": str(clinician.user_id),
                "changes": changes,
                "review_confirmed": True,
            },
        )

    async def save_medication_changes(
        self,
        patient_id: UUID,
        consultation_id: UUID,
        approval_id: str,
        changes: list[dict[str, Any]],
    ) -> dict[str, Any]:
        return await self._mcp.call_tool(
            "save_medication_changes",
            {
                "patient_id": str(patient_id),
                "consultation_id": str(consultation_id),
                "approval_id": approval_id,
                "changes": changes,
            },
        )

    async def record_workflow_event(
        self, action: str, consultation_id: UUID, workflow_type: str
    ) -> None:
        """Append a code-only workflow audit event through the existing MCP tool."""
        await self._mcp.call_tool(
            "record_audit_event",
            {
                "action": action,
                "record_type": "application",
                "record_id": str(consultation_id),
                "outcome": WORKFLOW_EVENT_OUTCOMES[action],
                "details": {"workflow_type": workflow_type, "auth_mode": "development"},
            },
        )

    # ---- Milestone 7 endpoint operations ---------------------------------------------

    async def validate_note(
        self, clinician: ClinicianIdentity, consultation_id: UUID, request: NoteValidationRequest
    ) -> NoteGuardrailOutcome:
        record = await self.get_record(clinician, request.patient_id, consultation_id)
        return run_note_guardrails(
            draft=request.draft,
            segments=request.source_segments,
            record=record,
            patient_id=request.patient_id,
        )

    async def approve_and_save_note(
        self, clinician: ClinicianIdentity, consultation_id: UUID, request: NoteApprovalRequest
    ) -> dict[str, Any]:
        outcome = await self.validate_note(clinician, consultation_id, request)
        check_approval(
            outcome.report,
            review_confirmed=request.review_confirmed,
            acknowledged_finding_ids=request.acknowledged_finding_ids,
        )
        approval = await self.approve_note(
            clinician, request.patient_id, consultation_id, outcome.content
        )
        saved = await self.save_note(
            request.patient_id, consultation_id, approval["approval_id"], outcome.content
        )
        return {
            "status": saved["status"],
            "note_id": saved["note_id"],
            "version": saved["version"],
            "approval_id": approval["approval_id"],
        }

    async def validate_follow_up(
        self,
        clinician: ClinicianIdentity,
        consultation_id: UUID,
        request: FollowUpValidationRequest,
    ) -> GuardrailReport:
        record = await self.get_record(clinician, request.patient_id, consultation_id)
        return run_follow_up_guardrails(
            draft=request.follow_up,
            segments=request.source_segments,
            record=record,
            patient_id=request.patient_id,
        )

    async def approve_and_create_follow_up(
        self,
        clinician: ClinicianIdentity,
        consultation_id: UUID,
        request: FollowUpApprovalRequest,
    ) -> dict[str, Any]:
        report = await self.validate_follow_up(clinician, consultation_id, request)
        check_approval(
            report,
            review_confirmed=request.review_confirmed,
            acknowledged_finding_ids=request.acknowledged_finding_ids,
        )
        approval = await self.approve_follow_up(
            clinician, request.patient_id, consultation_id, request.follow_up
        )
        created = await self.create_follow_up(
            request.patient_id, consultation_id, request.follow_up, approval["approval_id"]
        )
        return {
            "status": created["status"],
            "follow_up_request_id": created["request_id"],
            "appointment_confirmed": False,
            "approval_id": approval["approval_id"],
        }
