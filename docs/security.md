# Security and privacy review (Milestone 11)

Scope: the whole repository as of 2026-11-26. **This prototype is not production-ready.**
It has no real authentication or authorisation and must be used with synthetic data
only.

Legend: ✅ verified by code reading **and** an automated test · 🔎 verified by code
reading or a manual check only · ⚠️ finding / limitation.

## Required guarantees

| Guarantee | Status | Evidence |
|---|---|---|
| Backend is responsible for access control | ✅ (development identity only) | All clinical routes depend on `get_current_clinician`; the MCP server checks the consultation's clinician for reads and approvals. `test_another_clinicians_consultation_is_denied_and_audited`, `test_other_clinician_gets_403`. |
| React cannot access PostgreSQL directly | 🔎 | `fetch` is called only in `frontend/src/services/api.js` with `VITE_API_BASE_URL`. No database driver or URL in the frontend. |
| React cannot call MCP directly | 🔎 | No reference to port 8001 or `/mcp` in `frontend/src`. The MCP server sets no CORS headers, so browsers cannot read its responses cross-origin. |
| The LLM cannot approve or persist notes | ✅ | The OpenAI request has no tools. `review_confirmed` comes only from the doctor's request (`test_workflow_never_confirms_review_on_the_doctors_behalf`). |
| A BLOCK decision cannot be bypassed | ✅ | A BLOCK ends the workflow (`status: blocked`); resuming returns 409. The approval gate refuses BLOCK reports in the single-call endpoints. `test_unknown_allergy_status_is_never_written_as_no_known_allergies`, `test_contradictory_patient_record_blocks`. |
| Every clinical note requires doctor approval | ✅ | The MCP `save_clinical_note` tool requires an unconsumed approval whose hash matches the exact content. `test_mcp_rejects_hash_mismatch_and_reused_approval`, MCP `test_missing_approval_does_not_save_note`. |
| Single-use approval consumption | ✅ | `consumed_at` + target set in the save transaction; DB check constraint. Live reuse attempt rejected end to end; concurrent use tested in MCP `test_concurrent_calls_cannot_consume_the_same_approval_twice`. |
| Content hash verification | ✅ | SHA-256 of canonical JSON computed by the server's own serializer; edited content after approval is rejected. |
| Only synthetic patient data in development | 🔎 | All 51 dev patients have `SYNTHETIC-` reference codes; all user emails end in `example.invalid`; tests create fictional rows only. |

## Findings

### ⚠️ 1. No authentication or authorisation (known, by design for the prototype)
The backend acts as one configured user (`DEV_CLINICIAN_USER_ID`). Anyone who can reach
port 8000 acts as that clinician. The UI labels this ("Development identity · not a
production login"); startup logs a warning; audit rows record `auth_mode: development`.

### ⚠️ 2. The MCP server trusts the caller's claimed user ID
`approve_clinical_note` accepts `approving_user_id` from the caller, and the server has
no caller authentication. Any local process that can reach `127.0.0.1:8001` could
record an approval as the consultation's clinician and then save content, without the
backend's guardrails. The server binds to `127.0.0.1` by default, which limits this to
the local machine. Production needs mutual authentication between backend and MCP
server, and an approval signed by an authenticated user session.

### ⚠️ 3. Guardrails run only in the backend
The MCP server verifies *who* approved *which exact content*, not *whether the content
passed the guardrails*. This is acceptable only because finding 2 is mitigated by
local binding. Do not expose the MCP server on a network.

### ⚠️ 4. Workflow checkpoints store clinical text
With `WORKFLOW_CHECKPOINTER=postgres`, the `langgraph` schema holds transcripts, the
patient record, and drafts, with no retention or deletion policy and no encryption
beyond the database's own. Thread IDs never expire.

### ⚠️ 5. Text is sent to OpenAI
Note generation sends transcript segments and record facts (no patient name, date of
birth, or reference code; tested by `test_request_contains_sources_but_no_patient_identifiers`)
to the OpenAI API with `store: false`. Any real use needs a data processing agreement
and an approved deployment.

### 🔎 6. Application logs
Every application log call in `backend/app` and `mcp-server` logs fixed text plus codes
or exception type names only. `test_failures_never_log_the_key_or_clinical_text` covers
the generator. Uvicorn access logs record URL paths, which contain patient and
consultation UUIDs (identifiers, not clinical text).

### ✅ 7. LangSmith traces
Off by default. When enabled, one redacting client filters inputs, outputs and metadata
of every run, including LangGraph's automatic runs (`test_workflow_tracing.py`,
`test_trace_redaction_gaps.py`). Redaction is best-effort; the primary control is that
only summaries are passed to traces.

### 🔎 8. API keys and environment variables
`.env` and `.env.*` are git-ignored (only `*.env.example` is kept). The OpenAI and
LangSmith keys are `SecretStr` settings read from `backend/.env`; they are not logged.
The frontend `.env` contains only `VITE_API_BASE_URL`. Tests overwrite the OpenAI key
with a fake value and point the SDK at a closed local port.

### 🔎 9. CORS
`CORS_ORIGINS` is an explicit list (`http://localhost:5173`, `http://127.0.0.1:5173`);
a preflight from another origin returns 400 (checked against the running backend).
Methods and headers are `*`; credentials are not enabled (no cookies are used).

### 🔎 10. Frontend storage
Only the opaque workflow `thread_id` is stored, in `sessionStorage`. Transcripts,
drafts, and patient details stay in React state and are not persisted by the browser.

### ✅ 11. Audit completeness
Audited: record reads and denials, approvals recorded/refused, note persisted, save
failures, follow-up created/already scheduled, workflow started/blocked/rejected.
Details are codes only (checked in the end-to-end test).
Gaps: the dashboard list (`GET /api/consultations`) and the pending follow-ups list
(`GET /api/follow-up-requests`) are not audited, and the latter returns the
clinician-written follow-up reason by a direct read instead of through MCP; the doctor's
"edit" decisions are not audited separately; failure audits cannot be written while the
database is down; audit rows are append-only at the application level only (no
database role or tamper-evidence).

### ⚠️ 12. Duplicate follow-up requests are allowed
Two separately approved follow-up workflows on the same consultation create two
`pending_scheduling` requests (`test_second_follow_up_request_on_the_same_consultation`).
Each needs its own approval, so this is not an approval bypass, but a production
version should warn or deduplicate.

### 🔎 12b. Medication changes
Persisted only through `approve_medication_changes` → `save_medication_changes`: a
single-use, SHA-256-bound approval for one exact batch, consumed in the same transaction
as the writes. Tested: hash mismatch, reuse, wrong consultation, a note approval, another
clinician, incomplete prescriptions, all-or-nothing batches. Audit details hold counts
only, never medication names. Allergy cross-checks use a small fixed class table and are
NEEDS_REVIEW; **drug interactions are not checked** (no verified source). This is not
e-prescribing. The trust caveat in finding 2 applies here too: the MCP server trusts the
claimed approver ID.

### ⚠️ 13. Development endpoints enabled locally
`MCP_DEV_ENDPOINTS_ENABLED=true` in the local `.env` exposes MCP status, the tool list
and `health_check`. They expose no clinical tools. Disable outside local development.

## Not production-ready: required work

1. Real authentication (e.g. OIDC) and per-patient authorisation in the backend.
2. Authenticated backend↔MCP channel; approvals bound to an authenticated user session.
3. Retention, encryption and deletion policy for checkpoints and audit data; database
   roles that make audit tables insert-only.
4. A data processing agreement and approved hosting for the LLM provider.
5. Audit of list views and of every doctor decision; tamper-evident audit storage.
6. Rate limiting, request size limits at the proxy, TLS, and security headers.
