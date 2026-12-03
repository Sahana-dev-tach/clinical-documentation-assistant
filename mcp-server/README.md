# Clinical Documentation MCP Server

This is an independent Python MCP server. It uses the official MCP Python SDK (`mcp`
2.3.0 in the current `uv.lock`) and connects directly to the existing PostgreSQL
schema through SQLAlchemy 2.0 and psycopg 3. It does not run inside FastAPI and does
not import backend application code.

The read-only `get_patient_record` tool requires `patient_id`, `consultation_id`, and
`requesting_user_id`. It returns the record only when the consultation belongs to the
patient and the requester is that consultation's clinician. It returns demographics,
medical conditions, `current` and `unknown`-status medication rows, and recorded
allergy information. Empty collections are reported as missing records, not as
clinical negatives; unknown allergy status is preserved as `unknown`. Every read,
denial, and not-found lookup is audited (`patient_record.read` /
`patient_record.access_denied`) with identifiers and fixed codes only, never names,
dates of birth, or clinical text. The requester identity is claimed by the backend
(development mode, recorded as `auth_mode: development`); it is not authenticated.

The `approve_clinical_note` and `approve_follow_up_request` tools record that the
consultation's clinician reviewed and approved exact content (`review_confirmed` must
be `true`). They compute the content hash with the same serializers the save/create
tools use, so verification and single-use consumption stay in those tools unchanged.
Approvals are only allowed for `in_progress` or `completed` consultations and are
audited (`*.approval_recorded` / `*.approval_refused`).

The `save_clinical_note` tool persists a structured, versioned note only when a
single-use PostgreSQL approval matches the exact canonical content and next version.
The approval must be approved by the clinician assigned to the consultation. The tool
does not create approvals (see `approve_clinical_note`) and never trusts a caller- or
LLM-supplied approval flag.

The `create_follow_up_request` tool requires a separate approval with purpose
`follow_up_request`, a matching content hash, and explicit patient acceptance. It
creates only a `pending_scheduling` request; it never books or confirms an appointment.

The `approve_medication_changes` and `save_medication_changes` tools record and apply
one exact batch of clinician-approved medication changes (new, change, discontinue). The
batch is hashed canonically. The save verifies the approval (purpose
`medication_changes`, same consultation and clinician, unused), checks that any changed or
stopped medication is still active for the patient, then inserts or ends the rows,
consumes the approval, and audits counts only, all in one transaction. Changed and
stopped rows become `historical`; nothing is deleted. This is documentation only and
issues no prescription.

The `record_follow_up_not_needed` tool records the clinician's decision that a signed
note's follow-up plan needs no follow-up request. It takes a fixed reason code
(`arranged_elsewhere`, `plan_changed`, `patient_declined`), never free text. It requires
the consultation's clinician, a signed note, no active follow-up request (rejected or
cancelled ones do not count), and no earlier decision. The decision is stored on the
consultation and audited as `follow_up.not_needed_recorded`.

The `record_audit_event` tool is restricted to non-clinical MCP/application event
types, including the workflow events `workflow.started`, `workflow.blocked`, and
`workflow.rejected` (details limited to `workflow_type` and `auth_mode`). It records the MCP service as the actor because this prototype has no
authenticated caller identity. Clinical-note and follow-up success events are written
internally by their respective services in the same transaction as the clinical
write, approval consumption, and request creation.

## Start PostgreSQL and run (Windows PowerShell)

Start the existing PostgreSQL Compose service from the repository root:

```powershell
docker compose --env-file .\backend\.env up -d --wait db
```

In another PowerShell terminal, run the MCP server:

```powershell
Set-Location .\backend
uv run alembic upgrade head
Set-Location ..\mcp-server
uv sync
uv run python main.py
```

The server reads `DATABASE_URL` from the backend environment file, so it connects to
the same database as FastAPI. No credentials are stored in the MCP project. The
database uses host port 5433 by default; FastAPI remains on port 8000. The MCP server
binds to `127.0.0.1:8001`, with endpoint `http://127.0.0.1:8001/mcp`.

The host and port can be overridden for local development:

```powershell
$env:MCP_SERVER_HOST = "127.0.0.1"
$env:MCP_SERVER_PORT = "8001"
uv run python main.py
```

Run `python main.py` directly so the configured host and port are used. The SDK CLI
can select transport defaults independently and may not apply these settings.
If startup reports that port 8001 is already in use, inspect its owner before
stopping anything:

```powershell
Get-NetTCPConnection -LocalPort 8001 -State Listen |
    Select-Object LocalAddress, LocalPort, OwningProcess
```

The MCP server must not be switched to port 8000 to work around a conflict; that port
belongs to the FastAPI backend.

## Inspect with MCP Inspector

Keep the server running in one terminal. In a second PowerShell terminal, launch the
official Inspector:

```powershell
npx -y @modelcontextprotocol/inspector
```

In the Inspector page, select **Streamable HTTP**, enter
`http://127.0.0.1:8001/mcp`, and connect. Open **Tools** to list `health_check`,
`get_patient_record`, `approve_clinical_note`, `save_clinical_note`,
`approve_follow_up_request`, `create_follow_up_request`, and `record_audit_event`.

To call `get_patient_record` with a clearly fictional record, seed the existing
development database and look up its UUID. From the repository root:

```powershell
Set-Location .\backend
uv run --env-file .\.env python -m app.scripts.seed_database
Set-Location ..
docker compose --env-file .\backend\.env exec db psql -U clinical_app -d clinical_documentation -c "SELECT id, reference_code FROM patients WHERE reference_code = 'SYNTHETIC-DEMO-001';"
```

In Inspector, select `get_patient_record`, paste the returned UUIDs as `patient_id`,
`consultation_id`, and `requesting_user_id` (the consultation's clinician; see the
query below), and run the tool. Its result has `patient`, `medical_conditions`,
`current_medications`, and `allergies` sections.

### Prepare a synthetic approval for Inspector

Prefer the `approve_clinical_note` / `approve_follow_up_request` tools, or the backend
`/approve` endpoints, which create approvals after clinician review. The manual SQL
below remains for low-level demonstration only. For a local portfolio demonstration
only, create a clearly synthetic approval directly in your local
development database after applying the latest migration and seeding the fictional
development records. Never use this setup against production or real patient data.

Retrieve the fictional patient's IDs:

```powershell
docker compose --env-file .\backend\.env exec db psql -U clinical_app -d clinical_documentation -c "SELECT p.id AS patient_id, c.id AS consultation_id, u.id AS clinician_id FROM patients p JOIN consultations c ON c.patient_id = p.id JOIN users u ON u.id = c.clinician_id WHERE p.reference_code = 'SYNTHETIC-DEMO-001' AND u.email = 'example.clinician@example.invalid';"
```

In the MCP server directory, compute the hash for the same synthetic content that
will be sent to Inspector:

```powershell
Set-Location .\mcp-server
$contentHash = uv run python -c "from services.clinical_notes import serialize_note_content; print(serialize_note_content({'assessment': 'Synthetic portfolio test.'})[1])"
$contentHash
```

Using pgAdmin or `psql`, insert an approval for version 1, replacing the UUID
placeholders with the IDs above and the hash placeholder with the value printed by
`$contentHash`:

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

This synthetic row represents approval by the assigned clinician; the MCP server
still verifies its decision, clinician, consultation, exact content hash, and
version, then consumes it atomically. In Inspector, submit the matching patient,
consultation, and approval IDs with:

```json
{
  "content": {
    "assessment": "Synthetic portfolio test."
  }
}
```

The tool returns the saved note UUID, version, status, and approval-consumed flag.
The same approval cannot be submitted twice. Do not use real clinical content in
this local demonstration.

### Prepare a synthetic follow-up approval for Inspector

Follow-up approvals use the same local-only synthetic setup, but have purpose
`follow_up_request` and cannot authorize a clinical note. The approved hash binds the
exact patient, consultation, follow-up type, interval, reason, and patient response.
The interval is a request only; it is not an appointment date.

From `mcp-server\`, calculate the approval hash using the fictional patient and
consultation UUIDs from the query above:

```powershell
$patientId = '<patient-id>'
$consultationId = '<consultation-id>'
$approvalHash = uv run python -c "from uuid import UUID; from services.follow_up_requests import serialize_follow_up_request; print(serialize_follow_up_request(patient_id=UUID('$patientId'), consultation_id=UUID('$consultationId'), follow_up_type='routine review', interval_value=3, interval_unit='weeks', clinical_reason='Synthetic approved review reason.', patient_response='accepted')[1])"
$approvalHash
$approvalId = [guid]::NewGuid().ToString()
$approvalId
```

In pgAdmin or `psql`, insert a local synthetic approval with the clinician UUID from
the query and the printed hash:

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

In Inspector, call `create_follow_up_request` with:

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

The expected response has `status: "pending_scheduling"` and
`appointment_confirmed: false`; `scheduled_for` remains empty until a separate
scheduling workflow confirms an appointment. Declined or undocumented patient
acceptance, unstructured intervals, missing or mismatched approval, and an already
scheduled follow-up are rejected without creating a request.

### Verify audit events in MCP Inspector and pgAdmin

Select `record_audit_event` in Inspector and submit a synthetic, non-clinical event:

```json
{
  "action": "mcp.tool_invoked",
  "record_type": "mcp_tool",
  "record_id": "11111111-2222-4333-8444-555555555555",
  "outcome": "success",
  "details": {
    "workflow_stage": "manual_event",
    "tool_name": "health_check"
  }
}
```

The tool returns an event UUID, outcome, service actor identity, and correlation ID.
In pgAdmin's Query Tool, inspect the saved row using the returned `event_id`:

```sql
SELECT id, actor_type, actor_identifier, action, record_type, record_id,
       patient_id, consultation_id, occurred_at, outcome, correlation_id, details
FROM audit_events
WHERE id = '<event-id>';
```

The tool does not accept a caller-supplied actor identity, patient reference, or
consultation reference. Metadata keys and values are allowlisted; clinical text,
transcripts, credentials, and arbitrary free text are rejected. The public tool also
cannot submit the internal clinical-note or follow-up actions, preventing duplicate
or misleading success events.

The `[cli]` extra also includes the SDK's `mcp` CLI; `uv run mcp dev main.py` is
available for the SDK's stdio development workflow, but this project runs the actual
server over Streamable HTTP with `uv run python main.py`.

## Tests

From `mcp-server\`, load the backend environment so the tests can use the separate
`TEST_DATABASE_URL`:

```powershell
uv run pytest
```

Database tests require the configured PostgreSQL test database name to end in
`_test`. They insert only synthetic rows inside a transaction and roll it back;
they never connect tests to the application database. The test database must already
have the latest Alembic schema applied. Apply the migration to the test database
from `backend\` without printing its connection string:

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

If the test database already has the original tables but no `alembic_version` row,
verify that its schema matches the initial migration and run
`uv run alembic stamp 4487dc5c74e7` once before `upgrade head`. Stamping records the
existing baseline; it does not create or alter tables.

## Security boundary

The patient lookup is read-only, and write tools do not log note or reason content.
The audit service exposes insertion only; it has no ordinary update or delete
operation. This is application-level append-only behavior, not a guarantee of
tamper-proof storage. Production should use a database role limited to audit inserts
and reads, tightly restrict migration/administrative roles, define retention and
review policies, and add independent tamper-evidence controls such as protected
off-site log replication.

This prototype does not authenticate callers or authorize patient access or writes.
The fixed `clinical-documentation-mcp` service actor identifies the component that
recorded an event, not the human who initiated it. Production must supply trusted
authenticated actor identity, patient-level authorization, and a clinician approval
workflow. Internal success audit rows roll back with their associated clinical
transaction. Approval rejection and already-scheduled failures are recorded in a
separate transaction only after the clinical transaction has rolled back; a database
outage prevents durable failure logging. Direct database approval setup is only for
synthetic local testing.
