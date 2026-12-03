# 🧰 MCP server

[← Back to README](../README.md) · [All docs](../docs/README.md)

> [!NOTE]
> **At a glance:** an independent Python server built on the official MCP Python SDK
> (`mcp` 2.3.0 in `uv.lock`). It is the **only component that reads or writes clinical
> records**, talking to PostgreSQL through SQLAlchemy 2.0 and psycopg 3. It doesn't run inside
> FastAPI and doesn't import any backend code.

---

## 🛠️ The tools

| Tool | Type | What it does |
|---|---|---|
| `health_check` | – | Non-clinical liveness check |
| `get_patient_record` | 📖 read | Returns the record only if the consultation belongs to the patient **and** the requester is that consultation's clinician |
| `approve_clinical_note` | ✅ approve | Records that the clinician approved this exact note content |
| `save_clinical_note` | 💾 save | Saves the note only with a matching, unused approval |
| `approve_follow_up_request` | ✅ approve | Approves this exact follow-up request |
| `create_follow_up_request` | 💾 save | Creates a `pending_scheduling` request, never a booked appointment |
| `approve_medication_changes` | ✅ approve | Approves one exact batch of medication changes |
| `save_medication_changes` | 💾 save | Applies that batch |
| `record_follow_up_not_needed` | 💾 save | Records that a signed note's follow-up plan needs no request |
| `record_audit_event` | 📋 audit | Records non-clinical application events |

<details>
<summary><b><code>get_patient_record</code>: details</b></summary>

- Needs `patient_id`, `consultation_id` and `requesting_user_id`.
- Returns demographics, medical conditions, `current` and `unknown` medications (with each
  row's `id`, strength, duration and source consultation), a `medication_history` list, and
  recorded allergy information.
- **Empty lists are reported as missing records, not as clinical negatives.** Unknown allergy
  status stays `unknown`.
- Every read, denial and not-found lookup is audited (`patient_record.read` /
  `patient_record.access_denied`) with IDs and fixed codes only: never names, dates of birth
  or clinical text.

</details>

<details>
<summary><b>Approval and save tools: details</b></summary>

- **Approvals** (`approve_clinical_note`, `approve_follow_up_request`) need
  `review_confirmed: true` and work only for `in_progress` or `completed` consultations. They
  hash the content with the **same serializers** the save tools use, and are audited
  (`*.approval_recorded` / `*.approval_refused`). A note approval is refused if the
  consultation already has a signed note (`note_locked`).
- **`save_clinical_note`** saves a structured, versioned note only when a single-use approval
  matches the exact content and next version, and was given by the consultation's clinician.
  It never creates approvals and never trusts a caller- or AI-supplied approval flag.
- **`create_follow_up_request`** needs a separate approval with purpose `follow_up_request`, a
  matching hash and explicit patient acceptance.
- **Medication tools** hash the batch, then on save check the approval (purpose
  `medication_changes`, same consultation and clinician, unused) and that any changed or
  stopped medication is still active. Rows are inserted or ended, the approval is used up, and
  counts are audited, **all in one transaction**. Changed and stopped rows become
  `historical`; nothing is deleted. Documentation only: no prescription is issued.
- **`record_follow_up_not_needed`** takes a fixed reason (`arranged_elsewhere`,
  `plan_changed`, `patient_declined`), never free text. It needs the consultation's clinician,
  a signed note, no active request (rejected or cancelled don't count) and no earlier
  decision. Audited as `follow_up.not_needed_recorded`.
- **`record_audit_event`** accepts only non-clinical event types, including
  `workflow.started` / `workflow.blocked` / `workflow.rejected` (details limited to
  `workflow_type` and `auth_mode`). It records the MCP service as the actor. Clinical success
  events are written by the services themselves, in the same transaction as the clinical
  write.

</details>

> [!IMPORTANT]
> The requester identity is **claimed by the backend** and recorded as
> `auth_mode: development`. The backend → MCP connection isn't authenticated yet
> ([security.md](../docs/security.md)).

---

## 🚀 Run it (Windows PowerShell)

```powershell
# From the repository root: start PostgreSQL
docker compose --env-file .\backend\.env up -d --wait db

# Apply migrations, then start the server
Set-Location .\backend
uv run alembic upgrade head
Set-Location ..\mcp-server
uv sync
uv run python main.py
```

- The server reads `DATABASE_URL` from `backend/.env`, so it uses the same database as
  FastAPI. **No credentials are stored in this project.**
- It listens on **`127.0.0.1:8001`**, endpoint `http://127.0.0.1:8001/mcp`. The database uses
  port 5433, and FastAPI uses 8000.

Override the host or port for local development:

```powershell
$env:MCP_SERVER_HOST = "127.0.0.1"
$env:MCP_SERVER_PORT = "8001"
uv run python main.py
```

> [!TIP]
> Use `python main.py` directly so these settings apply (the SDK CLI may pick its own
> defaults). If port 8001 is already in use, check what owns it before stopping anything:
> `Get-NetTCPConnection -LocalPort 8001 -State Listen | Select-Object LocalAddress, LocalPort, OwningProcess`.
> **Never move MCP to port 8000**: that belongs to FastAPI.

---

## 🔍 Explore with MCP Inspector

With the server running, open a second terminal:

```powershell
npx -y @modelcontextprotocol/inspector
```

In Inspector, choose **Streamable HTTP**, enter `http://127.0.0.1:8001/mcp`, connect, and open
**Tools** to see all ten tools.

### Read a synthetic patient record

Seed the fictional data and look up the IDs (from the repository root):

```powershell
Set-Location .\backend
uv run --env-file .\.env python -m app.scripts.seed_database
Set-Location ..
docker compose --env-file .\backend\.env exec db psql -U clinical_app -d clinical_documentation -c "SELECT p.id AS patient_id, c.id AS consultation_id, u.id AS clinician_id FROM patients p JOIN consultations c ON c.patient_id = p.id JOIN users u ON u.id = c.clinician_id WHERE p.reference_code = 'SYNTHETIC-DEMO-001' AND u.email = 'example.clinician@example.invalid';"
```

In Inspector, run `get_patient_record` with those IDs as `patient_id`, `consultation_id` and
`requesting_user_id` (the clinician). The result has `patient`, `medical_conditions`,
`current_medications` and `allergies` sections.

### Record a synthetic audit event

Run `record_audit_event` with:

```json
{
  "action": "mcp.tool_invoked",
  "record_type": "mcp_tool",
  "record_id": "11111111-2222-4333-8444-555555555555",
  "outcome": "success",
  "details": {"workflow_stage": "manual_event", "tool_name": "health_check"}
}
```

It returns an event ID, the outcome, the service actor and a correlation ID. Check the row in
pgAdmin:

```sql
SELECT id, actor_type, actor_identifier, action, record_type, record_id,
       patient_id, consultation_id, occurred_at, outcome, correlation_id, details
FROM audit_events WHERE id = '<event-id>';
```

The tool doesn't accept a caller-supplied actor, patient or consultation. Detail keys and
values are allowlisted; clinical text, transcripts, credentials and free text are rejected.
It also can't submit the internal clinical-note or follow-up actions, which prevents fake
success events.

<details>
<summary><b>Advanced: hand-made synthetic approvals for Inspector</b></summary>

> [!CAUTION]
> **For a local portfolio demonstration only.** Normally use the `approve_*` tools or the app,
> which create approvals after clinician review. Never do this against production or real
> data.

**A note approval.** From `mcp-server\`, compute the hash of the content you'll send:

```powershell
$contentHash = uv run python -c "from services.clinical_notes import serialize_note_content; print(serialize_note_content({'assessment': 'Synthetic portfolio test.'})[1])"
$contentHash
```

Insert an approval for version 1 (replace the placeholders):

```sql
INSERT INTO approvals (
    id, clinical_note_id, consultation_id, approved_content_hash,
    approved_version, approving_user_id, decision, consumed_at, comments
)
VALUES (
    gen_random_uuid(), NULL, '<consultation-id>', '<content-hash>',
    1, '<clinician-id>', 'approved', NULL, 'Synthetic local test approval'
);
```

Call `save_clinical_note` with the matching patient, consultation and approval IDs and:

```json
{"content": {"assessment": "Synthetic portfolio test."}}
```

It returns the note ID, version, status and an approval-used flag. The server still checks the
decision, clinician, consultation, hash and version, and the same approval can't be used twice.

**A follow-up approval.** Purpose `follow_up_request`; it can't authorise a note. The hash
binds the patient, consultation, type, interval, reason and patient response:

```powershell
$patientId = '<patient-id>'
$consultationId = '<consultation-id>'
$approvalHash = uv run python -c "from uuid import UUID; from services.follow_up_requests import serialize_follow_up_request; print(serialize_follow_up_request(patient_id=UUID('$patientId'), consultation_id=UUID('$consultationId'), follow_up_type='routine review', interval_value=3, interval_unit='weeks', clinical_reason='Synthetic approved review reason.', patient_response='accepted')[1])"
$approvalHash
$approvalId = [guid]::NewGuid().ToString()
$approvalId
```

```sql
INSERT INTO approvals (
    id, clinical_note_id, consultation_id, approved_content_hash,
    approved_version, purpose, follow_up_request_id, approving_user_id,
    decision, comments
)
VALUES (
    '<approval-id>', NULL, '<consultation-id>', '<approval-hash>',
    NULL, 'follow_up_request', NULL, '<clinician-id>',
    'approved', 'Synthetic local follow-up approval'
);
```

Call `create_follow_up_request` with:

```json
{
  "patient_id": "<patient-id>",
  "consultation_id": "<consultation-id>",
  "follow_up_type": "routine review",
  "requested_interval_value": 3,
  "requested_interval_unit": "weeks",
  "clinical_reason": "Synthetic approved review reason.",
  "patient_response": "accepted",
  "approval_id": "<approval-id>"
}
```

**Expect** `status: "pending_scheduling"` and `appointment_confirmed: false`, with
`scheduled_for` empty. Declined or undocumented acceptance, unstructured intervals, missing or
mismatched approvals, and already-scheduled requests are rejected without creating anything.

</details>

The `[cli]` extra also includes the SDK's `mcp` CLI (`uv run mcp dev main.py` for stdio
development), but this project runs over Streamable HTTP with `uv run python main.py`.

---

## 🧪 Tests

```powershell
uv run pytest
```

- Database tests need `TEST_DATABASE_URL` (in `backend/.env`) to name a database ending in
  `_test`. They insert synthetic rows inside a transaction and roll it back. They never touch
  the app database.
- The test database needs the latest migrations. Apply them from `backend\` without printing
  the connection string:

```powershell
Set-Location ..\backend
$testDatabaseUrl = uv run python -c "from app.config.settings import Settings; value = Settings().test_database_url; print(value.get_secret_value() if value else '')"
if (-not $testDatabaseUrl) { throw 'TEST_DATABASE_URL is not configured.' }
if ($testDatabaseUrl -notmatch '_test(?:\?|$)') { throw 'Refusing to migrate a database that is not named *_test.' }
$env:DATABASE_URL = $testDatabaseUrl
uv run alembic upgrade head
Remove-Item Env:DATABASE_URL
Remove-Variable testDatabaseUrl
Set-Location ..\mcp-server
uv run pytest
```

If the test database already has the original tables but no `alembic_version` row, check that
its schema matches the first migration, then run `uv run alembic stamp 4487dc5c74e7` once
before `upgrade head`. Stamping records the starting point; it doesn't change any tables.

---

## 🔐 Security boundary

- The patient lookup is read-only, and write tools don't log note or reason content.
- The audit service only inserts; there's no ordinary update or delete. This is append-only
  **in the application**, not tamper-proof storage.
- The fixed `clinical-documentation-mcp` service actor identifies the component that wrote an
  event, not the person who started it.
- Success audit rows roll back with their clinical transaction. Refusals and
  "already scheduled" failures are recorded in a separate transaction after the rollback, so
  a database outage prevents failure logging.

**Production would need:** authenticated callers with a trusted user identity, patient-level
authorisation, a database role limited to audit inserts and reads, tightly restricted admin
roles, retention and review policies, and independent tamper-evidence (for example protected
off-site log copies).
