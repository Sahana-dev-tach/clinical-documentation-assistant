# 🏗️ Architecture

[← Back to README](../README.md) · [All docs](README.md)

> [!NOTE]
> **In one sentence:** React shows the screens, FastAPI runs the AI workflows and safety
> checks, an MCP server is the only thing allowed to read or write clinical records, and
> PostgreSQL stores everything. A clinician approves every note before it is saved.

This is a documentation-assistance application. It does not diagnose, triage, recommend
treatment or book appointments.

---

## 1. The big picture

```mermaid
flowchart TB
    Browser["⚛️ React + Vite<br/>:5173"]
    API["⚡ FastAPI backend<br/>:8000<br/>sign-in · LangGraph · guardrails · tracing"]
    LLM["🤖 OpenAI Responses API<br/>note drafts only"]
    MCP["🧰 MCP server<br/>:8001<br/>10 tools · SQLAlchemy"]
    DB[("🐘 PostgreSQL 17<br/>:5433")]

    Browser -->|"JSON over HTTP<br/>session cookie"| API
    API -->|draft request| LLM
    API -->|"MCP Streamable HTTP"| MCP
    MCP --> DB
    API -.->|"read-only lists,<br/>sign-in, checkpoints"| DB
```

| Part | Folder | Its job |
|---|---|---|
| **Frontend** | `frontend/` | Sign-in, dashboard, patient record, consultation workspace, note review, follow-ups. Talks **only** to the backend. |
| **Backend** | `backend/app/` | HTTP API, sign-in, input checks, LangGraph workflows, guardrails, the OpenAI call, tracing. |
| **MCP server** | `mcp-server/` | Reads patient records, records approvals, saves notes, writes audit events. **The final gate:** it re-hashes content, checks who approved, and uses each approval once. |
| **Database** | `database/migrations/`, `docker-compose.yml` | PostgreSQL schema, managed by Alembic. |

### The 10 MCP tools

| Reads | Approvals | Saves | Other |
|---|---|---|---|
| `get_patient_record` | `approve_clinical_note` | `save_clinical_note` | `health_check` |
| | `approve_follow_up_request` | `create_follow_up_request` | `record_audit_event` |
| | `approve_medication_changes` | `save_medication_changes` | `record_follow_up_not_needed` |

### Boundaries (checked in code and tests)

- 🚫 **React can't reach PostgreSQL or MCP.** `frontend/src/services/api.js` is the only file
  that calls `fetch`, and always against `VITE_API_BASE_URL` (the backend). No frontend file
  mentions port 8001, `/mcp` or a database URL.
- 📖 **The backend reads the database directly only for:** the dashboard list
  (`api/consultation_routes.py`), the pending follow-ups list (`api/follow_up_routes.py`, which
  includes the clinician-written reason), the approval reconciliation lookup
  (`workflows/runner.find_consumed_approval`), sign-in sessions, and the optional checkpoint
  store. **Every clinical read and every write goes through MCP.**
- 🤖 **The AI can't approve or save.** `services/note_generator.py` sends one request with no
  tools and returns a `NoteDraft`. Approval needs `review_confirmed`, which only the doctor's
  request can set. No workflow step sets it.

---

## 2. What the browser calls

| Screen | Backend calls ([api.md](api.md)) |
|---|---|
| Sign in | `POST /api/auth/login`, `GET /api/auth/me`, `POST /api/auth/logout` |
| Doctor dashboard | `GET /api/consultations`: the clinician's consultations with saved-note count and latest follow-up status |
| Patient details | `GET /api/consultations/{id}/patient-record?patient_id=` (through MCP, audited) |
| Consultation workspace | `POST /api/consultations/{id}/workflows/note` |
| Note review / edit / approve | `POST /api/workflows/{thread_id}/resume`, `GET /api/workflows/{thread_id}` |
| Follow-up request | `POST /api/consultations/{id}/workflows/follow-up`, then resume |
| Pending follow-ups | `GET /api/follow-up-requests?status=pending_scheduling` (view only), then the patient-record call |

**What the browser stores:** only the workflow `thread_id`, in `sessionStorage`
(`frontend/src/services/threadStore.js`), so a refresh can reload a paused workflow.
Transcripts, drafts and patient details live in React state only. The session token is in an
HttpOnly cookie that JavaScript can't read. See [authentication.md](authentication.md).

---

## 3. The clinical note workflow

Code: `backend/app/workflows/note/graph.py`

```mermaid
flowchart TD
    S([start]) --> VI[validate_input] --> GP["get_patient<br/>(MCP)"] --> VC[validate_context]
    VC --> GN["generate_note<br/>(OpenAI)"] --> VN[validate_note]
    VN --> DR{{"⏸ doctor_review"}}
    DR -->|edit| VN
    DR -->|reject| RJ[record_rejected]
    DR -->|approve| AG[approval_gate] --> AN[approve_note] --> SN[save_note]
    SN -->|"if medication changes"| AM[approve_medications] --> SM[save_medications]
    VN -.->|any BLOCK| BL[record_blocked]
```

Any BLOCK in the note report ends the run (`record_blocked`). Any failure ends it as
`failed`. Medication changes have their own report: a BLOCK there refuses approval but
doesn't end the run.

<details>
<summary><b>Step-by-step table</b></summary>

| Step | Code | What happens |
|---|---|---|
| Request | `api/workflow_routes.py` | A signed-in clinician is required (401 otherwise). |
| Input checks | Pydantic (`StartNoteWorkflowRequest`, `SourceSegment`) then `validate_input` | Empty or >20,000-character segment → 422. Empty list, >100,000 characters in total, or control characters → BLOCK. Text that looks like a prompt injection → NEEDS_REVIEW. |
| Get the patient | `get_patient` → MCP `get_patient_record` | Limited to this consultation and clinician, and audited. Retries only connection errors and timeouts (3 attempts). |
| Context checks | `validate_context` | Patient ID must match. A malformed record blocks. Conflicting allergy status → NEEDS_REVIEW. |
| Draft | `generate_note` → `services/note_generator.py` | Structured JSON, validated with `NoteDraft`. No patient identifiers are sent. Failures become codes (`generation_timeout`, `generation_rate_limited`, …) and stop the run. |
| Output guardrails | `validate_note` → `guardrails/pipeline.run_note_guardrails` | Evidence, terms, numbers, time units, negation, uncertainty, left/right, medications, absence and allergies. |
| Doctor review | `doctor_review` (`interrupt()`) | The run pauses and its state is saved. |
| Re-check edits | edit → `validate_note` | Edited drafts are always checked again. A BLOCK ends the run. |
| Approval gate | `approval_gate` → `guardrails/approval_gate.check_approval` | Needs `review_confirmed=true` and exactly the set of NEEDS_REVIEW finding IDs. Any BLOCK refuses. |
| MCP approval | `approve_note` → `approve_clinical_note` | The server checks the approver is the consultation's clinician and stores the SHA-256 of the content and the next version number. |
| MCP save | `save_note` → `save_clinical_note` | The server re-hashes the content, checks patient, consultation and version, uses up the approval, and inserts the note and an audit row in one transaction. |
| Database | `clinical_notes`, `approvals`, `audit_events` | |

</details>

### When a save times out

If the MCP save call times out or the connection drops, `save_note` checks
`approvals.consumed_at` to find out whether the save happened:

- **Approval used** → reported as saved, with the real note ID.
- **Can't tell** → status `save_unconfirmed`.

The save is **never retried automatically**, and a finished workflow can't be resumed.

### Follow-up after signing

If the signed note's follow-up plan says anything other than *"Not documented in this
consultation."*, the clinician must **either create a follow-up request or record that none
is needed**. Nothing is created automatically, and finishing the visit is never blocked.

| Where | What happens |
|---|---|
| **Right after saving** (`FollowUpDecision`) | A "Follow-up action required" card shows the plan, with two choices: **Create follow-up request** (opens the follow-up screen, with the transcript still in memory) or **No request needed** (a reason is required). |
| **Dashboard** (`follow_up_missing` flag) | True when the latest signed note has a plan, there's no active request (rejected or cancelled ones don't count) and no decision. Only the flag is returned, never the note text. Shown as a "Follow-up missing" badge, a filter, and a summary card. |
| **"No request needed"** (`POST /api/consultations/{id}/follow-up-not-needed` → MCP `record_follow_up_not_needed`) | Fixed reason codes only: `arranged_elsewhere`, `plan_changed`, `patient_declined`. MCP requires the consultation's clinician, a signed note, no active request and no earlier decision. Audited as `follow_up.not_needed_recorded`. |

Creating a follow-up later still needs the transcript, because the follow-up checks compare
against it and it's kept only in browser memory.

### 🔒 Signed notes are locked

A consultation has **at most one signed note**, and it is final: it can't be edited or
replaced, so there's never doubt about which version is the record. (Corrections will be
separate, linked addenda, which aren't built yet.) The lock is enforced at every layer:

| Layer | Where | Behaviour |
|---|---|---|
| MCP approval | `services/approvals.py` | Refuses with `note_locked` (audited as `clinical_note.approval_refused`). Also refuses a note for a visit that isn't `in_progress` (`note_requires_in_progress_visit`). |
| MCP save | `services/clinical_notes.py` | Refuses a second note even with a valid approval, and audits `clinical_note.locked`. The consultation row is locked `FOR UPDATE`, so two saves at once can't both succeed. Saving also marks an `in_progress` visit `completed` (with `ended_at`) in the same transaction, audited as `consultation.completed`. |
| Backend start | `runner.start_note_workflow` | Returns **409** `{"code": "note_locked"}` before any drafting. If the lock can't be checked (database down) it returns **503**: it never drafts when the state is unknown. |
| Backend approval | `approve_note` node | A draft paused while another draft was signed ends with `error_code: note_locked`. Nothing is written. |
| Frontend | `ConsultationPage`, `DashboardPage` | One badge per consultation: "In progress · note pending" or "Completed · note signed". The workspace shows a locked notice instead of the transcript form. Follow-up requests are still allowed. |

Consultations that already had several note versions before this rule existed keep them, and
are simply locked.

**Dashboard details:** "My patients" has filter buttons (All / In progress / Completed /
Follow-up pending, each with a count) that work together with search. "Recent
consultations" lists the five with the latest activity (`last_activity_at`: visit start,
latest signed note, or latest follow-up request, whichever is newest).

**A visit is `completed` only when its note is signed.** The seed creates every synthetic
visit as `in_progress`. Re-running `app.scripts.seed_synthetic_patients` corrects existing
rows: visits with a signed note become `completed`, others `in_progress` (cancelled visits
are left alone).

### 💊 Medication changes

The same OpenAI call also returns `medication_changes` (new / change / discontinue /
existing), stored separately from the note.

- `validate_note` checks them with `guardrails/medication_checks.py` (evidence, action
  wording, required details, allergy conflicts) into a separate `medication_report`.
  **Drug interactions are not checked.**
- The note graph's own `approval_gate` also requires `medications_confirmed` and the exact
  medication acknowledgements. It's typed with the note state on purpose, because LangGraph
  only passes a node the state keys its type declares.
- After `save_note` succeeds, `approve_medications` and `save_medications` save the batch
  through MCP.

Full details: [medications.md](medications.md).

---

## 4. The follow-up workflow

Code: `backend/app/workflows/follow_up/graph.py`. The clinician types the follow-up
details, so there's **no AI step**.

```mermaid
flowchart LR
    S([start]) --> VI[validate_input] --> GP[get_patient] --> VF[validate_follow_up]
    VF --> DR{{"⏸ doctor_review"}}
    DR -->|edit| VF
    DR -->|reject| RJ[record_rejected]
    DR -->|approve| AG[approval_gate] --> AF[approve_follow_up] --> SF[save_follow_up]
```

- It uses its **own approval** (`approve_follow_up_request`, purpose `follow_up_request`). A
  note approval can't create a follow-up, or the other way round. Both MCP and database
  constraints enforce this.
- Requests are created as **`pending_scheduling`**. Every view carries
  `appointment_confirmed: false`, and wording that describes a booked appointment is a BLOCK.

---

## 5. How the backend talks to MCP

- **Client:** `backend/app/mcp_client/client.py` wraps the official SDK `Client` over
  Streamable HTTP. It connects when FastAPI starts but doesn't stop startup if MCP is down,
  and it reconnects when needed. Arguments are checked against the server's JSON schemas
  before sending. Errors become typed exceptions (`MCPConnectionError`,
  `MCPRequestTimeoutError`, `MCPToolExecutionError`, …) and then HTTP 503 / 504 / 502.
- **Server:** `mcp-server/main.py` registers the tools in `mcp-server/tools/`. The logic is in
  `mcp-server/services/`. It doesn't import any backend code.
- **Identity:** the backend sends the clinician's ID as `requesting_user_id` /
  `approving_user_id`. The MCP server **trusts this claim**: the backend → MCP connection
  isn't authenticated yet (see [security.md](security.md)).

## 6. Database access

- SQLAlchemy 2.0 models in `backend/app/models/` are the source for the Alembic migrations in
  `database/migrations/` (current head `e5a8c3d2f1b4`).
- The MCP server has its own engine (`mcp-server/database/connection.py`) on the same
  `DATABASE_URL`.
- Tables and constraints: [database.md](database.md).

## 7. Approval and save, end to end

```mermaid
sequenceDiagram
    actor Doc as Clinician
    participant BE as Backend
    participant MCP as MCP server
    participant DB as PostgreSQL
    Doc->>BE: approve (review_confirmed + acknowledged IDs)
    BE->>BE: approval_gate: no BLOCK, exact acknowledgements
    BE->>MCP: approve_*
    MCP->>MCP: approver = consultation clinician? visit open?
    MCP->>DB: store sha256(content), version, purpose
    BE->>MCP: save / create
    MCP->>MCP: same patient and visit? hash equal? next version? approval unused?
    MCP->>DB: insert + use up approval + audit (one transaction)
```

Database constraints back this up: `approved_content_hash` must be 64 characters,
`consumed_at` must be set together with exactly one target matching the `purpose`,
`(consultation_id, version)` is unique for notes, and follow-up requests may only store
`patient_response = 'accepted'`.

## 8. Pause and resume (checkpoints)

Code: `backend/app/workflows/checkpointer.py`

| `WORKFLOW_CHECKPOINTER` | Where paused workflows live | After a backend restart |
|---|---|---|
| `memory` (default) | `InMemorySaver` | ❌ Lost |
| `postgres` | `langgraph` schema via LangGraph's `PostgresSaver` | ✅ Can be resumed |

The Postgres mode was tested by killing a real backend process mid-workflow and resuming
(`test_paused_workflow_survives_a_real_backend_restart`).

> [!WARNING]
> Checkpoints contain transcripts, records and drafts, and are never deleted automatically.

## 9. LangSmith tracing and redaction

Code: `backend/app/core/tracing.py` and `trace_redaction.py`

- **Off** unless `LANGSMITH_TRACING=true` **and** `LANGSMITH_API_KEY` is set.
- One LangSmith client with `hide_inputs` / `hide_outputs` / `hide_metadata` hooks redacts
  every run, including LangGraph's automatic node runs.
- MCP calls are traced as tool names and argument **key names** only. Guardrail runs are
  traced as decision and finding codes only.
- `test_workflow_tracing.py` runs a full workflow and checks that no transcript, record or
  draft text reaches the trace.

Redaction is an extra layer of protection, not a compliance guarantee.
