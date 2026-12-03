# 🛡️ Security and privacy review

[← Back to README](../README.md) · [All docs](README.md)

> [!CAUTION]
> **Not production-ready.** Clinicians sign in, but the backend → MCP connection isn't
> authenticated, and several controls a real deployment needs are missing (see
> [What production would need](#-what-production-would-need)). **Use synthetic data only.**

**How to read the status column:**
✅ checked in code **and** by an automated test · 🔎 checked in code or by hand only ·
⚠️ a finding or known limitation

---

## Guarantees

| Guarantee | Status | Evidence |
|---|---|---|
| **Only signed-in clinicians can use clinical endpoints** | ✅ | All clinical routes depend on `get_current_clinician`: a valid session cookie, or the development identity when there's no cookie and `APP_ENV` isn't production. The role is re-read from the database on every request. `test_auth.py`. |
| **Clinicians see only their own consultations** | ✅ | MCP checks the consultation's clinician for reads and approvals. `test_another_clinicians_consultation_is_denied_and_audited`, `test_other_clinician_gets_403`. |
| **React can't reach PostgreSQL** | 🔎 | `fetch` is called only in `frontend/src/services/api.js`, with `VITE_API_BASE_URL`. No database driver or URL in the frontend. |
| **React can't call MCP** | 🔎 | No reference to port 8001 or `/mcp` in `frontend/src`. The MCP server sets no CORS headers, so browsers can't read its responses. |
| **The AI can't approve or save** | ✅ | The OpenAI request has no tools. `review_confirmed` comes only from the doctor's request (`test_workflow_never_confirms_review_on_the_doctors_behalf`). |
| **A BLOCK can't be bypassed** | ✅ | A BLOCK ends the workflow (`status: blocked`), and resuming returns 409. `test_unknown_allergy_status_is_never_written_as_no_known_allergies`, `test_contradictory_patient_record_blocks`. |
| **Every note needs doctor approval** | ✅ | MCP `save_clinical_note` needs an unused approval whose hash matches the exact content. `test_mcp_rejects_hash_mismatch_and_reused_approval`, `test_missing_approval_does_not_save_note`. |
| **Approvals work only once** | ✅ | `consumed_at` and the target are set in the save transaction, backed by a database constraint. Tested end to end and under concurrency (`test_concurrent_calls_cannot_consume_the_same_approval_twice`). |
| **Content hash is verified** | ✅ | SHA-256 of canonical JSON, computed by the server's own serializer. Content edited after approval is rejected. |
| **Only synthetic data in development** | 🔎 | All 51 development patients have `SYNTHETIC-` codes, all emails end in `example.invalid`, and tests create fictional rows only. |

---

## Findings

### 🔑 1. Sign-in: done, with known gaps
Clinicians sign in with email and password (Argon2id). The session is an HttpOnly cookie,
with CSRF protection and timeouts ([authentication.md](authentication.md)).

Remaining gaps:
- ⚠️ When `DEV_CLINICIAN_IDENTITY_ENABLED=true` and `APP_ENV` isn't `production`, requests
  **without** a cookie act as the development clinician. Keep it `false` whenever the sign-in
  page is used.
- ⚠️ Failed-attempt counting is in memory and per process, so it resets on restart.
- ⚠️ No password reset by email and no multi-factor sign-in.

### ⚠️ 2. The MCP server trusts the caller's user ID
`approve_clinical_note` accepts `approving_user_id` from the caller, and the MCP server
doesn't authenticate callers. Any local process that can reach `127.0.0.1:8001` could record
an approval as the consultation's clinician and save content, skipping the backend's
guardrails. Audit rows still record `auth_mode: development` for this reason.

**Why it's tolerable for now:** the server binds to `127.0.0.1` by default, so only the local
machine can reach it. **Production needs** mutual authentication between backend and MCP,
and approvals tied to an authenticated user session.

### ⚠️ 3. Guardrails run only in the backend
MCP checks *who* approved *which exact content*, not *whether it passed the guardrails*. This
is acceptable only because of the local binding in finding 2. **Never expose the MCP server
on a network.**

### ⚠️ 4. Workflow checkpoints store clinical text
With `WORKFLOW_CHECKPOINTER=postgres`, the `langgraph` schema holds transcripts, the patient
record and drafts. There is no retention or deletion policy, no encryption beyond the
database's own, and thread IDs never expire.

### ⚠️ 5. Text is sent to OpenAI
Note generation sends transcript segments and record facts to OpenAI with `store: false`. It
does **not** send the patient's name, date of birth or reference code
(`test_request_contains_sources_but_no_patient_identifiers`). Real use would need a data
processing agreement and an approved deployment.

### 🔎 6. Application logs
Log calls in `backend/app` and `mcp-server` write fixed text plus codes or exception type
names only. Sign-in logs record only the user ID. `test_failures_never_log_the_key_or_clinical_text`
covers the generator. Uvicorn access logs include URL paths, which contain patient and
consultation UUIDs (identifiers, not clinical text).

### ✅ 7. LangSmith traces
Off by default. When on, one redacting client filters the inputs, outputs and metadata of
every run, including LangGraph's automatic runs (`test_workflow_tracing.py`,
`test_trace_redaction_gaps.py`). Redaction is best-effort. The main control is that only
summaries are passed to traces.

### 🔎 8. API keys and environment files
`.env` and `.env.*` are git-ignored (only `*.env.example` is committed). The OpenAI and
LangSmith keys are `SecretStr` settings and are never logged. The frontend `.env` holds only
`VITE_API_BASE_URL`. Tests replace the OpenAI key with a fake one and point the SDK at a closed
local port.

### 🔎 9. CORS
`CORS_ORIGINS` is an explicit list (`http://localhost:5173`, `http://127.0.0.1:5173`).
Credentials are allowed so the browser can send the session cookie, which is why the origins
must be listed exactly. A preflight from another origin returns 400.

### 🔎 10. Browser storage
Only the workflow `thread_id` is stored, in `sessionStorage`. The session token is in an
HttpOnly cookie that JavaScript can't read. The CSRF token is kept in memory only.
Transcripts, drafts and patient details stay in React state.

### ✅ 11. Audit trail
**Audited:** record reads and denials, approvals recorded and refused, notes saved, save
failures, follow-ups created or already scheduled, "no follow-up needed" decisions, and
workflows started, blocked and rejected. Details are codes only, which the end-to-end test
checks.

**Gaps:**
- The dashboard list and the pending follow-ups list aren't audited. The latter returns the
  clinician-written reason by a direct read instead of through MCP.
- The doctor's "edit" decisions aren't audited separately.
- Failure audits can't be written while the database is down.
- Audit rows are append-only in the application only. There's no database role or
  tamper-evidence.

### ⚠️ 12. Duplicate follow-up requests are allowed
Two separately approved follow-up workflows on one consultation create two
`pending_scheduling` requests (`test_second_follow_up_request_on_the_same_consultation`).
Each needs its own approval, so it isn't a bypass, but a production version should warn or
deduplicate.

### 🔎 13. Medication changes
Saved only through `approve_medication_changes` → `save_medication_changes`: a single-use,
SHA-256-bound approval for one exact batch, used up in the same transaction as the writes.

- **Tested:** hash mismatch, reuse, wrong consultation, using a note approval, another
  clinician, incomplete prescriptions, all-or-nothing batches.
- Audit details hold counts only, never medication names.
- The allergy cross-check uses a small fixed class table and gives NEEDS_REVIEW. **Drug
  interactions are not checked.** This is not e-prescribing.
- Finding 2 applies here too: MCP trusts the claimed approver ID.

### ⚠️ 14. Development endpoints
`MCP_DEV_ENDPOINTS_ENABLED=true` exposes MCP status, the tool list and `health_check`. They
expose no clinical tools and are always off when `APP_ENV=production`. Turn them off outside
local development.

---

## 🚧 What production would need

1. **Stronger sign-in and access:** multi-factor sign-in, password reset, persistent rate
   limiting, and per-patient authorisation (or an identity provider such as OIDC).
2. **An authenticated backend ↔ MCP channel**, with approvals tied to an authenticated user
   session.
3. **Data policies:** retention, encryption and deletion for checkpoints and audit data, plus
   database roles that make audit tables insert-only.
4. **LLM provider:** a data processing agreement and approved hosting.
5. **Fuller audit:** list views and every doctor decision, with tamper-evident storage.
6. **Hardening:** rate limiting and request size limits at the proxy, TLS, and security
   headers.
