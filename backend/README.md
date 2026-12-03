# ⚡ Backend

[← Back to README](../README.md) · [All docs](../docs/README.md)

> [!NOTE]
> **At a glance:** a FastAPI app (its own `uv` project) that signs clinicians in, runs the
> LangGraph note and follow-up workflows, applies the safety guardrails, asks OpenAI for
> drafts, and talks to the MCP server for every clinical read and write.

**Contents:** [Run](#-run-it) · [Database](#-database-and-migrations) ·
[MCP](#-check-the-mcp-connection) · [Sign-in](#-sign-in) · [Guardrails](#-guardrails) ·
[Workflows](#-langgraph-workflows) · [Checkpoints](#-pause-and-resume-checkpoints) ·
[OpenAI](#-openai-note-generation) · [Tracing](#-langsmith-tracing-optional) ·
[Tests](#-tests) · [Data](#-synthetic-data)

## 📁 What's inside `app/`

| Folder | Purpose |
|---|---|
| `api/` | HTTP routes: sign-in, dashboard, patient records, workflows, development MCP routes |
| `core/` | Sign-in and sessions, development identity, tracing, trace redaction |
| `workflows/` | LangGraph note and follow-up graphs, runner, checkpointer |
| `guardrails/` | Input, context, output and medication checks, plus the approval gate |
| `services/` | MCP-backed clinical service and the OpenAI note generator |
| `mcp_client/` | Wrapper around the official MCP SDK client |
| `models/` | SQLAlchemy models (the source of the database schema) |
| `prompts/` | Prompt templates, kept in version control |
| `scripts/` | Seeding, passwords, example workflow runs, trace check |

---

## 🚀 Run it

```powershell
cd backend
uv sync
uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

- Safe defaults live in `app/config/settings.py`. Secrets (database URLs, passwords, API keys)
  go only in the git-ignored `backend/.env`.
- Database and MCP connections are opened **when first needed**. The app tries MCP at startup
  but **still starts if MCP is down**, retries when a request needs it, and closes the
  session on shutdown.
- `MCP_SERVER_URL` is normally `http://127.0.0.1:8001/mcp`. `MCP_CLIENT_TIMEOUT_SECONDS` limits
  how long to wait.

**Development endpoints** (`MCP_DEV_ENDPOINTS_ENABLED=true`, off by default) expose MCP
status, the tool list and the non-clinical `health_check` only, never arbitrary tool calls.
Don't turn them on in a public deployment.

---

## 🐘 Database and migrations

**1. Configure.** Copy the example and set a private password, `DATABASE_URL` and
`TEST_DATABASE_URL` in `backend\.env`. The test URL must point at a **separate** database
whose name ends in `_test`. URL-encode special characters in passwords.

```powershell
Copy-Item backend\.env.example backend\.env
notepad backend\.env
```

**2. Start PostgreSQL** and create the test database (once per new Docker volume):

```powershell
docker compose --env-file backend\.env up -d --wait db
docker compose --env-file backend\.env exec db createdb -U clinical_app clinical_documentation_test
```

If you change `POSTGRES_USER`, use the same value in `createdb`.

**3. Apply migrations** from `backend/`:

```powershell
uv sync
uv run alembic upgrade head
```

**After changing a model,** generate a migration, review it, then apply it:

```powershell
uv run alembic revision --autogenerate -m "Describe the schema change"
uv run alembic upgrade head
```

Alembic compares the models with PostgreSQL and writes the differences as ordered revision
scripts, so every environment applies the same changes. The app never creates tables on
startup. PostgreSQL uses host port **5433** (to avoid clashing with a local server on 5432),
and a named Docker volume keeps the data between restarts.

---

## 🔌 Check the MCP connection

With `MCP_SERVER_URL=http://127.0.0.1:8001/mcp` and `MCP_DEV_ENDPOINTS_ENABLED=true`, start
the MCP server (`cd mcp-server; uv run python main.py`) and the backend, then:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/dev/mcp/status
Invoke-RestMethod http://127.0.0.1:8000/api/dev/mcp/tools
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/dev/mcp/health-check
```

<details>
<summary><b>Run the opt-in live MCP integration test</b></summary>

This test uses a real MCP server and writes only a synthetic patient to `TEST_DATABASE_URL`
(and removes it afterwards). The MCP server **must** also use the test database, never the
app database.

Terminal 1, the MCP server on the test database:

```powershell
Set-Location .\backend
$testDatabaseUrl = uv run python -c "from app.config.settings import Settings; value = Settings().test_database_url; print(value.get_secret_value() if value else '')"
if (-not $testDatabaseUrl) { throw 'TEST_DATABASE_URL is not configured.' }
if ($testDatabaseUrl -notmatch '_test(?:\?|$)') { throw 'Refusing to use a non-test database.' }
$env:DATABASE_URL = $testDatabaseUrl
Set-Location ..\mcp-server
uv run python main.py
```

Terminal 2:

```powershell
Set-Location .\backend
$env:MCP_SERVER_URL = "http://127.0.0.1:8001/mcp"
$env:MCP_INTEGRATION_TESTS = "1"
uv run pytest tests\test_mcp_live_integration.py
Remove-Item Env:MCP_SERVER_URL, Env:MCP_INTEGRATION_TESTS
```

The test lists the MCP tools, calls `health_check`, and reads the synthetic patient's record
through MCP and PostgreSQL.

</details>

---

## 🔑 Sign-in

Clinicians sign in with email and password. The session is an HttpOnly cookie, with CSRF
protection and timeouts. Accounts are created with `app.scripts.set_password`. There's no
sign-up. **Full guide: [docs/authentication.md](../docs/authentication.md).**

### Development identity (scripts and tests only)

```dotenv
DEV_CLINICIAN_IDENTITY_ENABLED=true
DEV_CLINICIAN_USER_ID=<users.id of the seeded fictional clinician>
```

> [!WARNING]
> This is **not authentication.** It applies only to requests **without** a session cookie
> (a cookie always wins), and it's ignored when `APP_ENV=production`. A startup warning is
> logged. Keep it `false` when you use the sign-in page. When it's off and there's no
> session, clinical endpoints return `401`.

---

## 🚦 Guardrails

Code: `app/guardrails/`. Pure, rule-based, with no external calls.

| Layer | File | What it checks |
|---|---|---|
| **Input** | `input_checks.py` | Duplicate, empty or oversized sources, control characters, prompt-injection markers (flagged for review, never removed) |
| **Context** | `context.py` | Patient identity matches. Facts are `CONFIRMED_PRESENT` / `CONFIRMED_ABSENT` / `UNKNOWN`. An empty record is **never** confirmed absence; only a recorded `no_known_allergies` row is. |
| **Output** | `output_checks.py`, `evidence.py` | Quotes must appear word for word in the cited source. Terms, numbers, time units, left/right, certainty and negation (both directions) are checked against the quote. Medication details are checked against the record and the consultation. Absence and "booked appointment" wording are hard blocks. |
| **Medications** | `medication_checks.py` | See [docs/medications.md](../docs/medications.md) |
| **Approval** | `approval_gate.py` | `block` findings refuse approval. `needs_review` findings need their exact IDs acknowledged. `review_confirmed` must be true. The MCP server is still the final gate. |

Each draft has nine sections, each `documented` / `uncertain` / `not_documented`, made of
typed statements with word-for-word evidence quotes.

> Matching is **lexical and cautious**: correct paraphrases may be sent for review. It doesn't
> understand clinical meaning and doesn't replace clinician review.

---

## 🔄 LangGraph workflows

Code: `app/workflows/`. Think of it as a flowchart: each box is a Python function (a
**node**), the boxes share one dictionary (the **state**), and LangGraph saves a checkpoint
after each box so it can pause and resume.

```mermaid
flowchart LR
    A[record_start] --> B[validate_input] --> C[get_patient] --> D[validate_context]
    D --> E["generate_note<br/>(OpenAI)"] --> F[validate_note] --> G{{"⏸ doctor_review"}}
    G -->|edit| F
    G -->|reject| R[record_rejected]
    G -->|approve| H[approval_gate] --> I[approve_note] --> J[save_note]
```

Any BLOCK → `record_blocked` → end. Errors → end with status `failed`.

The **follow-up workflow** is a separate graph with the same review steps but no
`validate_context` or `generate_note`, because the clinician writes the draft:
`validate_follow_up` → `doctor_review` → `approval_gate` → `approve_follow_up` →
`save_follow_up`.

<details>
<summary><b>Where each piece lives</b></summary>

| Path (under `app/workflows/`) | Purpose |
|---|---|
| `common/state.py` | `BaseWorkflowState`, the doctor's `ReviewDecision`, runtime `WorkflowContext` |
| `common/nodes/` | Nodes shared by both workflows: audit (`record_start` / `record_blocked` / `record_rejected`), `validate_input`, `get_patient`, `approval_gate`, the shared `ask_doctor()` pause, helpers |
| `common/edges/routing.py` | `continue_or_stop`, used after every ordinary step |
| `note/` | `NoteState`, nodes (`validate_context`, `generate_note`, `validate_note`, `doctor_review`, `approve_note`, `save_note`, medication nodes), routing, `graph.py` |
| `follow_up/` | `FollowUpState`, nodes (`validate_follow_up`, `doctor_review`, `approve_follow_up`, `save_follow_up`), routing, `graph.py` |
| `runner.py` | Start / resume / status, per-thread locks |
| `checkpointer.py` | Memory or PostgreSQL checkpoints |

</details>

Endpoints are listed in [docs/api.md](../docs/api.md).

### Safety rules built into the workflows

- ✋ **Nothing is approved or saved** until the doctor resumes with `approve` and
  `review_confirmed: true`. No node ever sets that flag.
- ⛔ **Any BLOCK ends the workflow.** NEEDS_REVIEW findings need the exact acknowledged IDs.
- 🔁 **Edits always go back through validation** before they can be approved.
- 📆 **Note and follow-up approvals are separate MCP tools.** Follow-ups are always
  `pending_scheduling` with `appointment_confirmed: false`.
- 🔂 **Only `get_patient` (read-only) retries.** Approve and save never retry automatically. If
  a save's result is unknown, the approval row is checked; if it wasn't used, the status is
  `save_unconfirmed` for a person to check.
- 👤 **Only the clinician who started a workflow** can view or resume it. Resumes at the same
  time are refused (409).
- 📋 `workflow.started`, `workflow.blocked` and `workflow.rejected` are audited through MCP,
  with codes only.

> [!TIP]
> When a paused workflow resumes, LangGraph re-runs the paused node from its first line. So
> `doctor_review` does nothing with side effects before `interrupt()`.

**Try it from the command line** (backend and MCP running, development identity on):

```powershell
uv run python -m app.scripts.run_demo_workflow            # pauses for review
uv run python -m app.scripts.run_demo_workflow --approve  # approve and save
uv run python -m app.scripts.run_demo_workflow --reject   # reject, nothing saved
```

---

## 💾 Pause and resume (checkpoints)

Set `WORKFLOW_CHECKPOINTER=postgres` in `backend/.env` to store LangGraph checkpoints in the
existing database (`langgraph-checkpoint-postgres`), so paused workflows survive a restart.
The default, `memory`, loses them.

- At startup the app creates a separate **`langgraph` schema** and LangGraph's own tables
  (safe to repeat, not managed by Alembic). If that fails, startup fails instead of quietly
  falling back to memory.
- Thread IDs include the workflow type (`note:<uuid>`, `follow_up:<uuid>`), so a paused
  workflow is found again after a restart.
- **Approval safety is unchanged:** resuming still needs the doctor's decision, approvals are
  still exact-content and single-use, and finished workflows can't be resumed.
- The sync `PostgresSaver` is used (async calls run in a worker thread), because psycopg's
  async mode doesn't work with Windows' default event loop.

> [!WARNING]
> Checkpoints contain consultation text, the patient record and drafts, and are never
> deleted automatically. **Synthetic data only.**

---

## 🤖 OpenAI note generation

`generate_note` asks an OpenAI model for a draft (`app/services/note_generator.py`, prompt in
`app/prompts/clinical_note_prompt.txt`). Set these in your private `backend/.env`:

```dotenv
OPENAI_API_KEY=<your key>
OPENAI_MODEL=<model name>
OPENAI_TIMEOUT_SECONDS=60       # optional
OPENAI_MAX_OUTPUT_TOKENS=4000   # optional
OPENAI_TEMPERATURE=             # optional; leave empty for models that reject temperature
OPENAI_MAX_RETRIES=0            # optional; 0–2 automatic SDK retries
```

| What | How |
|---|---|
| **What's sent** | Consultation segments, plus the record's allergies, medications and conditions. **No** name, date of birth or IDs. Requests use `store=False`. |
| **What comes back** | JSON matching `NoteDraft`, validated strictly. A missing section or field is rejected, never filled in. The model can't mark statements `clinician_authored`. |
| **What happens next** | The draft goes through `validate_note` and doctor review like any other. The model never approves or saves. |
| **Failures** | The workflow ends as `failed` with one code: `generation_not_configured`, `generation_timeout`, `generation_rate_limited`, `generation_auth_failed`, `generation_request_rejected` (for example an unknown model, or temperature on a model that rejects it), `generation_service_error`, `generation_incomplete`, `generation_refused`, `generation_invalid_response`, `generation_failed`. Start a new workflow to try again. |
| **Logs** | Codes only, never the key, transcript or patient details. |
| **Tests** | Never call OpenAI: `tests/conftest.py` swaps in `tests/mock_note_generator.py`, and `tests/test_note_generator.py` uses a fake client. |

---

## 🔍 LangSmith tracing (optional)

Off by default. To turn it on, set these in your private `backend/.env`:

```dotenv
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=<your key>
LANGSMITH_PROJECT=clinical-documentation-assistant-dev
# LANGSMITH_ENDPOINT=https://eu.api.smith.langchain.com  # only for non-US or self-hosted
```

At startup, `app/core/tracing.py` configures a client whose `hide_inputs`, `hide_outputs` and
`hide_metadata` hooks run `app/core/trace_redaction.py` on every run. When tracing is off it's
explicitly disabled, so a stray `LANGSMITH_TRACING` shell variable can't turn it on. A missing
key logs a warning and turns tracing off.

**What's traced:**
- `mcp.list_tools`: tool count and names
- `mcp.call_tool:<tool>`: tool name, argument **key names** and result **key names**, never
  the values
- LangGraph nodes: clinical values arrive as `[REDACTED_…]`
- Errors: exception type and a cleaned message, without stack traces

**What redaction replaces:** values under secret keys (`api_key`, `password`, `token`,
`authorization`, …) and clinical or identifier keys (`patient*`, `*name`, `dob`, `nhs`,
`transcript`, `note`, `content`, `messages`, `prompt`, …), any string over 200 characters,
and patterns such as emails, UUIDs, dates, long numbers, bearer tokens, API keys and URLs with
credentials.

> [!CAUTION]
> Redaction is best-effort. It does **not** by itself make tracing HIPAA- or UK
> GDPR-compliant. Use synthetic data only.

**Verify** (sends two traces with synthetic data, reads them back, checks redaction):

```powershell
uv run pytest tests\test_tracing.py -v
uv run python -m app.scripts.verify_langsmith_tracing
```

View traces at https://smith.langchain.com → **Tracing Projects** → your project. Filter by
tag `mcp` or name `mcp.call_tool:health_check`.

---

## 🧪 Tests

```powershell
uv run pytest
```

- Model tests don't need PostgreSQL.
- Database tests use only `TEST_DATABASE_URL`, require its name to end in `_test`, and roll
  back their records.
- The live MCP test is opt-in (`MCP_INTEGRATION_TESTS=1`, see above).

Results and scenarios: [docs/testing.md](../docs/testing.md).

**Dependencies:** `pyproject.toml` declares them and `uv.lock` pins the versions. Use
`uv add <package>` (runtime) or `uv add --dev <package>` (development), then commit the
updated lockfile.

---

## 🧑‍🔬 Synthetic data

```powershell
uv run python -m app.scripts.seed_database             # fictional sample patient + clinician
uv run python -m app.scripts.seed_synthetic_patients   # 50 synthetic patients
```

Both are safe to re-run and contain only clearly fictional records. Profiles:
[docs/synthetic-data.md](../docs/synthetic-data.md).
