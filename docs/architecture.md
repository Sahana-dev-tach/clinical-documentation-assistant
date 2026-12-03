# Architecture

This document describes how the components of the Clinical Documentation Assistant fit
together, as implemented at the end of Milestone 11. It is a documentation-assistance
prototype: a clinician reviews, edits, and approves every note and follow-up request.
It does not diagnose, triage, recommend treatment, or book appointments.

## Components and boundaries

```
 Browser (React, Vite :5173)
     │  HTTPS/JSON, fetch() to VITE_API_BASE_URL only
     ▼
 FastAPI backend (:8000)  ──────────────►  OpenAI Responses API (note drafts only)
     │  ├─ dev clinician identity (NOT authentication)
     │  ├─ LangGraph note workflow / follow-up workflow
     │  ├─ guardrails (input, context, output, approval gate)
     │  ├─ LangSmith tracing (optional, redacted)
     │  └─ read-only dashboard query (SQLAlchemy)
     │  MCP Streamable HTTP (official MCP Python SDK client)
     ▼
 MCP server (:8001, separate process, separate uv project)
     │  9 tools: health_check, get_patient_record, approve_clinical_note,
     │  save_clinical_note, approve_follow_up_request, create_follow_up_request,
     │  approve_medication_changes, save_medication_changes, record_audit_event
     │  SQLAlchemy 2.0 + psycopg 3
     ▼
 PostgreSQL 17 (Docker, :5433)  — public schema (Alembic) + langgraph schema (checkpoints)
```

| Component | Folder | Responsibility |
|---|---|---|
| Frontend | `frontend/` | Doctor dashboard, patient context, consultation workspace, note review/edit/approval, follow-up request. Talks only to the backend. |
| Backend | `backend/app/` | HTTP API, request validation, development identity, LangGraph orchestration, guardrails, OpenAI call, tracing. |
| MCP server | `mcp-server/` | Patient-record reads, approvals, persistence, and audit events. Final gate for approvals: re-hashes content, checks who approved, consumes the approval once. |
| Database | `database/migrations/`, `docker-compose.yml` | PostgreSQL schema managed by Alembic. |

Verified boundaries (checked in code and tests):

- **React cannot reach PostgreSQL or MCP.** `frontend/src/services/api.js` is the only
  place that calls `fetch`, always against `VITE_API_BASE_URL` (the backend). No
  frontend file references port 8001, `/mcp`, or a database URL.
- **The backend's only direct database access** is the read-only dashboard list
  (`api/consultation_routes.py`), the read-only pending follow-ups list
  (`api/follow_up_routes.py`, which includes the clinician-written follow-up reason),
  the read-only approval reconciliation lookup
  (`workflows/runner.find_consumed_approval`), and the optional checkpoint store.
  Every clinical read and every write goes through MCP tools.
- **The LLM cannot approve or persist.** `services/note_generator.py` sends one
  request with no tools and returns a `NoteDraft`. Approval needs `review_confirmed`,
  which only the doctor's `ReviewDecision` request body can set; no node sets it.

## React and FastAPI interaction

The frontend calls these backend endpoints (details in [api.md](api.md)):

| Screen | Calls |
|---|---|
| Doctor dashboard | `GET /api/consultations` (the clinician's own consultations with saved-note count and latest follow-up status) |
| Patient details | `GET /api/consultations/{id}/patient-record?patient_id=` (through MCP, audited) |
| Consultation workspace | `POST /api/consultations/{id}/workflows/note` |
| Note review / edit / approval | `POST /api/workflows/{thread_id}/resume`, `GET /api/workflows/{thread_id}` |
| Follow-up request | `POST /api/consultations/{id}/workflows/follow-up`, then resume |
| Pending follow-ups | `GET /api/follow-up-requests?status=pending_scheduling` (view only), then the patient-record endpoint |

The browser keeps only the opaque workflow `thread_id` in `sessionStorage`
(`frontend/src/services/threadStore.js`), so a refresh can reload a paused workflow.
Transcripts, drafts, and patient details are held in React state only.

## LangGraph clinical note workflow

`backend/app/workflows/note/graph.py`:

```
record_start → validate_input → get_patient → validate_context → generate_note
  → validate_note → doctor_review ⏸ ─┬─ approve → approval_gate → approve_note → save_note
                                     │     [medication changes] → approve_medications
                                     │                          → save_medications
                                     ├─ edit    → validate_note (checked again)
                                     └─ reject  → record_rejected
Any BLOCK in the note report → record_blocked → END. Any failure → END ("failed").
Medication changes have their own report: a BLOCK there refuses approval, not the run.
```

| Expected step | Node / code | Notes |
|---|---|---|
| FastAPI | `api/workflow_routes.py` | Dev identity required (401 otherwise). |
| Input validation | Pydantic (`StartNoteWorkflowRequest`, `SourceSegment`) then `validate_input` | Empty / >20,000-char segment → 422. Empty list, >100,000 chars in total, control characters → BLOCK. Prompt-injection-like text → NEEDS_REVIEW. |
| Patient retrieval through MCP | `get_patient` → `get_patient_record` | Consultation-scoped, clinician-scoped, audited. Retries connection errors/timeouts only (3 attempts). |
| Clinical context validation | `validate_context` | Patient ID must match; malformed record blocks; conflicting allergy status → NEEDS_REVIEW. |
| OpenAI note generation | `generate_note` → `services/note_generator.py` | Structured JSON output validated with `NoteDraft`. Patient identifiers are not sent. Failures become codes (`generation_timeout`, `generation_rate_limited`, …) and stop the workflow. |
| Output guardrails | `validate_note` → `guardrails/pipeline.run_note_guardrails` | Evidence, terms, numbers, time units, negation, uncertainty, laterality, medication, absence and allergy checks. |
| Doctor review and editing | `doctor_review` (`interrupt()`) | Workflow pauses; state is checkpointed. |
| Revalidation | edit → `validate_note` | An edited draft is always checked again; a BLOCK ends the workflow. |
| Doctor approval | `approval_gate` → `guardrails/approval_gate.check_approval` | Needs `review_confirmed=true` and the exact set of NEEDS_REVIEW finding IDs; any BLOCK refuses. |
| MCP approval verification | `approve_note` → `approve_clinical_note` | Server checks the approver is the consultation's clinician and stores the SHA-256 of the canonical content and next version. |
| MCP persistence | `save_note` → `save_clinical_note` | Server re-hashes the content, checks patient/consultation/version, consumes the approval, inserts the note and audit row in one transaction. |
| PostgreSQL | `clinical_notes`, `approvals`, `audit_events` | |

Save outcome handling (`save_note`): if the MCP call times out or the connection
drops, the node reads `approvals.consumed_at` to learn whether the save happened. If
the approval was consumed the note is reported as saved with its real ID; if the
outcome cannot be established the status is `save_unconfirmed`. The save is **never
retried automatically**, and a finished workflow cannot be resumed again.

### Follow-up after signing

If the signed note's follow-up plan says anything other than "Not documented in this
consultation.", the clinician must **either create the follow-up request or record that
none is needed**. Nothing is created automatically, and completing the visit is never
blocked.

| Step | Where | Behaviour |
|---|---|---|
| Right after saving | `FollowUpDecision` (ConsultationPage) | "Follow-up action required" card showing the plan: **Create follow-up request** (opens the follow-up screen with the transcript still in memory) or **No request needed** with a required reason. |
| Dashboard | `GET /api/consultations` → `follow_up_missing` | True when the latest signed note has a plan, there is no active request (rejected or cancelled ones do not count), and no decision. Only this flag is returned, never the note text. Shown as a "Follow-up missing" badge, a filter in My patients, and a "Follow-ups missing" summary card that applies the filter. Reopening such a consultation shows the card again. |
| "No request needed" | `POST /api/consultations/{id}/follow-up-not-needed` → MCP `record_follow_up_not_needed` | Fixed reason code only (`arranged_elsewhere`, `plan_changed`, `patient_declined`). The MCP server requires the consultation's clinician, a signed note, no active request and no earlier decision. Stored on `consultations` and audited as `follow_up.not_needed_recorded`. |

Creating a follow-up later still needs the consultation transcript: the follow-up checks
compare the request against it, and the transcript is kept only in browser memory.

### Signed notes are locked

A consultation has at most one signed note. Once it is saved it is final: it cannot be
edited or replaced by a new draft, so there is never a question of which version is the
official record. Corrections will be recorded as separate, linked addenda (not
implemented yet). The lock is enforced at every layer:

| Layer | Where | Behaviour |
|---|---|---|
| MCP approval | `services/approvals.py` | `approve_clinical_note` refuses (`note_locked`, audited as `clinical_note.approval_refused`). It also refuses a note for any visit that is not `in_progress` (`note_requires_in_progress_visit`). |
| MCP save | `services/clinical_notes.py` | `save_clinical_note` refuses a second note, even with a valid approval, and audits `clinical_note.locked`. The consultation row is locked `FOR UPDATE`, so two concurrent saves cannot both succeed. Saving the note also sets an `in_progress` consultation to `completed` (with `ended_at`) in the same transaction, audited as `consultation.completed`. |
| Backend start | `runner.start_note_workflow` | `POST /consultations/{id}/workflows/note` returns **409** `{"code": "note_locked"}` before any generation. If the lock cannot be checked (database down) it returns **503**: it never drafts on an unknown state. |
| Backend approval | `approve_note` node | A draft that was paused while another draft was signed ends with `error_code: note_locked`. Nothing is written. |
| Frontend | `ConsultationPage`, `DashboardPage` | One badge per consultation: "In progress · note pending" or "Completed · note signed". Filter buttons in "My patients" (All / In progress / Completed / Follow-up pending, each with a patient count) work together with the search, in the browser. Recent consultations and the summary cards always show everything. The workspace shows a locked notice instead of the transcript form, and hides "Start a new note". Follow-up requests are still allowed. |

Consultations that already had several note versions before this rule existed keep
those rows unchanged. They are simply locked.

The dashboard's "Recent consultations" lists the five with the latest activity
(`last_activity_at` from `GET /api/consultations`: the visit start, the latest signed
note, or the latest follow-up request, whichever is newest). **A visit is `completed` only when its note is signed.** The seed creates every synthetic
visit as `in_progress`, and re-running `app.scripts.seed_synthetic_patients` corrects
existing rows: a visit with a signed note becomes `completed`, any other one
`in_progress` (cancelled visits are left alone).

### Medication changes (Milestone 12)

The same OpenAI call also returns `medication_changes` (new / change / discontinue /
existing). They are stored separately from the note. `validate_note` checks them with
`guardrails/medication_checks.py` (evidence, action wording, required details, allergy
conflicts; interactions are **not** checked) into a separate `medication_report`. The
note graph's own `approval_gate` node also requires `medications_confirmed` and the exact
medication acknowledgements. It is typed with the note state on purpose: LangGraph passes
a node only the state keys its type declares. After `save_note` succeeds,
`approve_medications` and `save_medications` persist the batch through the new MCP tools.
Details: [medications.md](medications.md).

## LangGraph follow-up workflow

`backend/app/workflows/follow_up/graph.py`. The clinician supplies the follow-up
details, so there is no generation step:

```
record_start → validate_input → get_patient → validate_follow_up
  → doctor_review ⏸ ─┬─ approve → approval_gate → approve_follow_up → save_follow_up
                     ├─ edit    → validate_follow_up
                     └─ reject  → record_rejected
```

The approval is separate (`approve_follow_up_request`, purpose `follow_up_request`);
a note approval cannot create a follow-up and vice versa (enforced by the MCP server
and by database check constraints). The request is created as `pending_scheduling`.
Every follow-up workflow view carries `appointment_confirmed: false`; wording that
describes a booked/confirmed appointment is a BLOCK.

## MCP client/server communication

- Client: `backend/app/mcp_client/client.py` wraps the official SDK `Client` over
  Streamable HTTP. It connects during FastAPI startup but does not fail startup if
  the server is down; it reconnects on demand. Arguments are validated against the
  server's advertised JSON schemas before sending. Errors map to typed exceptions
  (`MCPConnectionError`, `MCPRequestTimeoutError`, `MCPToolExecutionError`, …) and
  then to HTTP 503/504/502.
- Server: `mcp-server/main.py` registers the tools in `mcp-server/tools/`; the logic
  is in `mcp-server/services/`. It does not import backend code.
- Identity: the backend passes the development clinician's ID as
  `requesting_user_id` / `approving_user_id`. The MCP server **trusts this claim**;
  it has no caller authentication (see [security.md](security.md)).

## PostgreSQL and SQLAlchemy integration

- SQLAlchemy 2.0 typed models live in `backend/app/models/` and are the source for
  Alembic migrations in `database/migrations/` (head `1228e47a905b`).
- The MCP server has its own engine (`mcp-server/database/connection.py`) using the
  same `DATABASE_URL`.
- Tables, fields, and constraints: [database.md](database.md).

## Approval and persistence flow

```
doctor approves (review_confirmed + acknowledged IDs)
  → backend approval_gate (no BLOCK, exact acknowledgements)
  → MCP approve_*            : approver == consultation clinician? consultation open?
                               store sha256(canonical content), version, purpose
  → MCP save / create        : same patient? same consultation? hash equal? version next?
                               approval unconsumed? → insert + consume + audit (1 transaction)
```

Database constraints back this up: `approved_content_hash` must be 64 characters,
`consumed_at` must be set together with exactly one target matching the `purpose`,
`(consultation_id, version)` is unique for notes, and follow-up requests may only
store `patient_response = 'accepted'`.

## Workflow checkpoints

`backend/app/workflows/checkpointer.py`. The default is `InMemorySaver` (lost on
restart). With `WORKFLOW_CHECKPOINTER=postgres` (the setting in the local
`backend/.env`) checkpoints are stored in the `langgraph` schema through LangGraph's
`PostgresSaver`, and paused workflows survive a backend restart. This was verified
by killing a real backend process mid-workflow and resuming
(`test_paused_workflow_survives_a_real_backend_restart`). Checkpoints contain
transcripts, records, and drafts, and are never deleted automatically.

## LangSmith tracing and redaction

`backend/app/core/tracing.py` and `trace_redaction.py`. Tracing is off unless
`LANGSMITH_TRACING=true` **and** `LANGSMITH_API_KEY` is set. A single LangSmith client
with `hide_inputs` / `hide_outputs` / `hide_metadata` hooks redacts every run,
including LangGraph's automatic node runs. MCP calls are traced as tool names and
argument key names only; guardrail runs as decision and finding codes only.
`test_workflow_tracing.py` runs a full workflow and asserts that no transcript,
record, or draft text reaches the trace payloads. Redaction is best-effort defence in
depth, not a compliance guarantee.
