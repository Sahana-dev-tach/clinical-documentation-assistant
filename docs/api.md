# API

Base URL `http://localhost:8000`. Interactive OpenAPI docs: `http://localhost:8000/docs`.
All examples use fictional data.

**Identity.** Every clinical endpoint resolves the caller through the
**development-only** clinician identity (`DEV_CLINICIAN_IDENTITY_ENABLED=true` and
`DEV_CLINICIAN_USER_ID`). There is no login, token, or session. When it is disabled the
endpoints return `401 {"detail": "Clinician authentication is not configured."}`.

## Health and MCP status

| Method | Path | Notes |
|---|---|---|
| GET | `/api/health` | `{"status": "ok", "message": "Backend is running."}` |
| GET | `/api/dev/mcp/status` | Only when `MCP_DEV_ENDPOINTS_ENABLED=true`. `{"status": "connected", "tool_count": 7}` |
| GET | `/api/dev/mcp/tools` | Tool names and descriptions (dev only) |
| POST | `/api/dev/mcp/health-check` | Calls the non-clinical `health_check` tool (dev only) |

## Dashboard and patient context

### `GET /api/consultations`

The current clinician's consultations, newest first, read directly from PostgreSQL.
No allergies, medications, or conditions are returned here.

```json
[{
  "consultation_id": "8f0c…",
  "status": "completed",
  "started_at": "2026-03-02T09:00:00+00:00",
  "saved_note_count": 0,
  "latest_follow_up_status": null,
  "pending_follow_up_count": 0,
  "patient": {"id": "1b2d…", "reference_code": "SYNTHETIC-PT-008",
              "given_name": "Hazel", "family_name": "Testwood", "date_of_birth": "1984-05-11"}
}]
```

Errors: `503` when the database is unreachable.

### `GET /api/follow-up-requests?status=pending_scheduling`

The current clinician's follow-up requests with one status, newest first, read directly
from PostgreSQL (read-only, not audited). `status` defaults to `pending_scheduling`; any
other value from the `follow_up_requests` status list is accepted, and an unknown value is
`422`. Each request appears once; a patient with several requests appears once per
request. Used by the Pending follow-ups screen.

```json
[{
  "follow_up_request_id": "0c6f…",
  "status": "pending_scheduling",
  "follow_up_type": "routine review",
  "clinical_reason": "Review in 4 weeks if the pain persists",
  "requested_interval_value": 4,
  "requested_interval_unit": "weeks",
  "patient_response": "accepted",
  "created_at": "2026-11-26T10:00:00+00:00",
  "consultation": {"consultation_id": "8f0c…", "status": "completed",
                   "started_at": "2026-11-26T09:00:00+00:00",
                   "patient": {"id": "1b2d…", "reference_code": "SYNTHETIC-PT-002", "…": "…"}}
}]
```

Errors: `401` no identity, `422` unknown status, `503` database unreachable. Nothing here
schedules or changes a request.

### `GET /api/consultations/{consultation_id}/patient-record?patient_id={uuid}`

The record through the MCP `get_patient_record` tool. Allowed only when the consultation
belongs to the patient and to the requesting clinician; every read and denial is
audited.

```json
{
  "patient": {"id": "1b2d…", "reference_code": "SYNTHETIC-PT-008", "given_name": "Hazel",
              "family_name": "Testwood", "date_of_birth": "1984-05-11"},
  "allergies": {"information_status": "available", "items": [
    {"status": "known_allergy", "substance": "Penicillin", "reaction": "Rash", "severity": "moderate"}]},
  "current_medications": {"information_status": "available", "items": [
    {"name": "Cetirizine", "dose": "10 mg", "route": "oral", "frequency": "once daily",
     "status": "current", "started_on": null, "ended_on": null}]},
  "medical_conditions": {"information_status": "available", "items": [
    {"name": "Allergic rhinitis", "status": "active"}]}
}
```

Errors: `403` record not available for this clinician/consultation (also for an unknown
patient or consultation), `503` MCP unavailable, `504` MCP timeout, `422` invalid UUID.

## Workflows

### `POST /api/consultations/{consultation_id}/workflows/note`

Starts the note workflow: input checks → record via MCP → context checks → OpenAI draft
→ output guardrails → **pause for review**. Nothing is approved or saved.

```json
{
  "patient_id": "1b2d…",
  "source_segments": [
    {"id": "s1", "text": "Patient reports a sore throat for two days."},
    {"id": "s2", "text": "Throat examination shows mild redness."}
  ]
}
```

`source_segments`: up to 200 items; `id` matches `^[A-Za-z0-9_-]{1,64}$` and must not
start with `record.`; `text` 1–20,000 characters after trimming. Unknown fields are
rejected.

Response (a workflow view):

```json
{
  "thread_id": "note:c3e08147-f1fb-4e69-ba09-ceb5d43bca07",
  "workflow_type": "note",
  "status": "awaiting_review",
  "report": {
    "decision": "needs_review",
    "findings": [{"code": "POSSIBLE_PROMPT_INJECTION", "severity": "needs_review",
                  "field_path": "sources[3]", "id": "4be1f0a9c2d36e71",
                  "message": "Text resembles instructions to an AI system; review before relying on it."}]
  },
  "draft": {"presenting_complaint": {"status": "documented", "statements": ["…"]}, "…": "…"},
  "content": {"presenting_complaint": "Sore throat for two days",
              "allergies": "Not documented in this consultation.", "…": "…"}
}
```

`draft` is the structured, evidence-cited draft (what an edit sends back); `content` is
the exact text the clinician approves and the MCP server hashes.

### `POST /api/consultations/{consultation_id}/workflows/follow-up`

Same `patient_id` and `source_segments`, plus the clinician's follow-up details:

```json
{
  "patient_id": "1b2d…",
  "source_segments": [{"id": "s3", "text": "Plan to review in 2 weeks if symptoms persist."}],
  "follow_up": {
    "follow_up_type": "routine review",
    "requested_interval_value": 2,
    "requested_interval_unit": "weeks",
    "clinical_reason": "Review in 2 weeks if symptoms persist",
    "patient_response": "accepted",
    "provenance": "clinician_authored",
    "evidence": [{"source_id": "s3", "quote": "review in 2 weeks if symptoms persist"}]
  }
}
```

The view always contains `"appointment_confirmed": false`.

### `POST /api/workflows/{thread_id}/resume`

The doctor's decision on a paused workflow.

```json
{"action": "approve", "review_confirmed": true, "acknowledged_finding_ids": ["4be1f0a9c2d36e71"]}
{"action": "edit", "draft": { "…edited NoteDraft…": "" }}
{"action": "edit", "follow_up": { "…edited FollowUpDraft…": "" }}
{"action": "reject"}
```

Rules: `acknowledged_finding_ids` must equal the IDs of all NEEDS_REVIEW findings
exactly; `review_confirmed` must be `true`; only `edit` may carry content. An edit is
validated again and needs a fresh approval.

Saved note:

```json
{"thread_id": "note:c3e0…", "workflow_type": "note", "status": "saved",
 "approval_id": "5d1e…", "note_id": "a7c4…", "version": 1, "refusal_code": null, "…": "…"}
```

Created follow-up request:

```json
{"thread_id": "follow_up:9e2b…", "workflow_type": "follow_up", "status": "saved",
 "follow_up_request_id": "0c6f…", "follow_up_request_status": "pending_scheduling",
 "appointment_confirmed": false, "approval_id": "e41a…"}
```

### Medication changes in the note workflow

The view also returns `medication_changes` (the extracted list), `medication_report`
(its own decision and findings), `medication_conflicts` (possible allergy conflicts with
the recorded substance, reaction and severity), and after approval `medication_status`
(`saved` / `failed` / `save_unconfirmed`), `medication_error_code`, and
`medication_result` (created / ended medication IDs). When `medication_changes` is not
empty, approval also needs:

```json
{"action": "approve", "review_confirmed": true, "acknowledged_finding_ids": [],
 "medications_confirmed": true, "acknowledged_medication_finding_ids": ["…"]}
```

An edit may carry `medication_changes` (the full edited list; removing an item rejects
it). Extra refusal codes: `MEDICATION_REVIEW_NOT_CONFIRMED`,
`MEDICATION_BLOCKING_FINDINGS`, `MEDICATION_ACKNOWLEDGEMENT_MISMATCH`. The patient record
now includes each medication's `id`, `strength`, `duration`, `source_consultation_id`,
and a `medication_history` list. See [medications.md](medications.md).

### `GET /api/workflows/{thread_id}`

Returns the current view of the clinician's own workflow (used after a page refresh).

## Workflow statuses and codes

| `status` | Meaning |
|---|---|
| `awaiting_review` | Paused for the doctor. `refusal_code` explains why the last decision could not proceed. |
| `blocked` | A BLOCK finding stopped the workflow. Nothing was approved or saved. Start again with corrected input. |
| `rejected` | The doctor rejected it. Nothing was saved. |
| `saved` | The note was saved / the follow-up request was created (confirmed by the MCP server or by the consumed approval). |
| `failed` | Stopped with `error_code`; nothing was saved. |
| `save_unconfirmed` | The save/create call failed in a way that leaves the outcome unknown (`error_code: save_outcome_unknown`). **Not** reported as saved, **not** retried. Check the database or dashboard before doing anything else. |

`refusal_code`: `REVIEW_NOT_CONFIRMED`, `ACKNOWLEDGEMENT_MISMATCH`, `BLOCKING_FINDINGS`,
`INVALID_REVIEW` (malformed decision), `INVALID_EDIT` (edited content failed schema
validation).

`error_code`: `record_unavailable`, `mcp_unavailable`, `mcp_error`, `audit_unavailable`,
`approval_failed`, `save_rejected`, `save_outcome_unknown`, and generation codes
`generation_timeout`, `generation_rate_limited`, `generation_invalid_response`,
`generation_incomplete`, `generation_refused`, `generation_auth_failed`,
`generation_request_rejected`, `generation_service_error`, `generation_not_configured`,
`generation_failed`.

HTTP errors for workflows: `401` no identity, `403` another clinician's workflow,
`404` unknown thread, `409` not waiting for review (finished, blocked, rejected,
unconfirmed) or already being processed, `422` invalid body.

## Resume behaviour

- Pausing uses LangGraph `interrupt()`; the state is saved by the checkpointer after
  every node. With `WORKFLOW_CHECKPOINTER=postgres` a paused workflow can be resumed
  after a backend restart; with the default in-memory saver it is lost.
- One resume at a time per thread (an in-process lock). A second concurrent resume
  gets `409`. The lock is per backend process.
- A finished workflow (saved, blocked, rejected, failed, save_unconfirmed) cannot be
  resumed; there is no automatic retry of a save.
- Thread IDs never expire; there is no TTL on checkpoints.

## Milestone 7 single-call endpoints (still available)

`POST /api/consultations/{id}/clinical-note/validate`, `…/clinical-note/approve`,
`…/follow-up-request/validate`, `…/follow-up-request/approve`. They run the same
guardrails, approval gate, and MCP tools in one request without LangGraph. The approve
endpoints return `409` with `refusal_code`, `message`, and `report` when the gate
refuses. The React app uses the workflow endpoints.
