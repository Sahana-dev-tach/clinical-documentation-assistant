# AI Clinical Documentation Assistant

A prototype that helps an outpatient clinician turn a consultation transcript into a
structured clinical note and, separately, a follow-up request. The clinician reviews,
edits, and approves everything that is saved.

> **Documentation assistance only.** This is not a diagnostic, triage, treatment, or
> appointment-booking system. It has **no real authentication** and must be used with
> **synthetic data only**. It is not production-ready (see [Known limitations](#known-limitations)).

## Problem statement

Writing consultation notes takes clinicians a lot of time. Large language models can
draft notes quickly, but they can invent findings, turn "possible" into "confirmed", or
write "no known allergies" when the allergy status is unknown. This project explores how
to use an LLM for drafting while keeping the clinician, and deterministic safety checks,
in control of what enters the record.

## Key features

- Doctor dashboard and patient context loaded from PostgreSQL through the backend and MCP.
- OpenAI-generated **structured, evidence-cited** draft notes (nine sections; missing
  information stays "Not documented in this consultation.").
- Deterministic guardrails: input checks, patient-context checks (three-state facts:
  present / confirmed absent / unknown), and output checks on evidence, numbers, time
  units, negation, uncertainty, laterality, medications, absence, and allergies. Results
  are **PASS / NEEDS_REVIEW / BLOCK**.
- Doctor review, editing (always re-validated), rejection, and approval with explicit
  confirmation and acknowledgement of every NEEDS_REVIEW finding.
- Exact-content, single-use approvals enforced by the MCP server (SHA-256 content hash,
  consumed in the same transaction as the save).
- Medication changes extracted from the consultation (new, change, discontinue,
  existing), checked for evidence, missing details and possible allergy conflicts,
  reviewed in a separate Medication review section, and saved through MCP with their own
  single-use approval. Changes and discontinuations keep the old row as history, and the
  next consultation reads the updated list. **Documentation only: no prescription is
  issued or sent, and drug interactions are not checked.**
- A separate follow-up workflow with its own approval, always created as
  `pending_scheduling`, never as a booked appointment.
- LangGraph workflows that pause for review and can resume after a backend restart
  (PostgreSQL checkpoints).
- Audit events for record reads and denials, approvals, saves, and workflow outcomes,
  containing codes and identifiers only.
- Optional LangSmith tracing through a redacting client.

## Technology stack

| Layer | Technology |
|---|---|
| Frontend | React 19, Vite, plain CSS, Vitest + Testing Library |
| Backend | Python 3.11, FastAPI, Pydantic v2, LangGraph 1.2, OpenAI Python SDK (Responses API), LangSmith |
| MCP | Official MCP Python SDK, Streamable HTTP transport, separate `uv` project |
| Data | PostgreSQL 17 (Docker), SQLAlchemy 2.0, psycopg 3, Alembic |
| Tooling | `uv`, npm, pytest |

## Architecture overview

```
React (:5173) ──HTTP──► FastAPI (:8000) ──MCP Streamable HTTP──► MCP server (:8001) ──► PostgreSQL (:5433)
                           │  LangGraph workflows, guardrails, dev identity
                           └──► OpenAI (note drafts only; no tools; cannot approve or save)
```

- React talks only to FastAPI; it never reaches MCP or the database.
- All clinical reads and writes go through MCP tools. The backend reads PostgreSQL
  directly only for the dashboard list, approval reconciliation, and workflow checkpoints.
- Note flow: input validation → patient record via MCP → context validation → OpenAI
  draft → output guardrails → **doctor review** (edit → re-validate) → approval gate →
  MCP approval → MCP save → PostgreSQL.

Details: [docs/architecture.md](docs/architecture.md).

## Project folder structure

```
backend/                 FastAPI app (uv project)
  app/api/               HTTP routes (dashboard, clinical, workflows, MCP dev routes)
  app/workflows/         LangGraph note and follow-up graphs, runner, checkpointer
  app/guardrails/        input, context, output checks and approval gate
  app/services/          MCP-backed service and OpenAI note generator
  app/mcp_client/        MCP SDK client wrapper
  app/core/              development identity, tracing, trace redaction
  app/models/            SQLAlchemy models
  app/prompts/           version-controlled prompt templates
  app/scripts/           seed scripts and demo scripts
  tests/                 unit, workflow, database, end-to-end, evaluation tests
mcp-server/              independent MCP server (uv project): tools/, services/, tests/
frontend/                React app: pages/, components/, hooks/, services/
database/migrations/     Alembic environment and revisions
docs/                    architecture, database, API, security, testing, demo
docker-compose.yml       local PostgreSQL
```

## Prerequisites

- Windows PowerShell (the commands below use it); Docker Desktop
- Python 3.11 and [uv](https://docs.astral.sh/uv/)
- Node.js and npm
- An OpenAI API key, only for generating notes. Tests do not need one.

## Environment configuration

The backend and the MCP server both read `backend\.env` (git-ignored). Create it from
the example and fill in private values:

```powershell
Copy-Item backend\.env.example backend\.env
notepad backend\.env
Copy-Item frontend\.env.example frontend\.env     # VITE_API_BASE_URL=http://localhost:8000
```

| Variable | Purpose |
|---|---|
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `POSTGRES_PORT` | Docker database |
| `DATABASE_URL` | Application database (`postgresql+psycopg://…`) |
| `TEST_DATABASE_URL` | Separate test database; its name must end in `_test` |
| `MCP_SERVER_URL` | `http://127.0.0.1:8001/mcp` |
| `MCP_CLIENT_TIMEOUT_SECONDS`, `MCP_DEV_ENDPOINTS_ENABLED` | MCP client timeout; dev status routes |
| `OPENAI_API_KEY`, `OPENAI_MODEL` (+ optional timeout/tokens/temperature/retries) | Note generation |
| `WORKFLOW_CHECKPOINTER` | `memory` (default) or `postgres` (survives restarts) |
| `DEV_CLINICIAN_IDENTITY_ENABLED`, `DEV_CLINICIAN_USER_ID` | Development-only identity (**not authentication**) |
| `LANGSMITH_TRACING`, `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT` | Optional tracing |
| `CORS_ORIGINS` | Allowed frontend origins |

Never commit `.env` files or put secrets in `VITE_` variables, which are bundled into
browser code.

## Installation, database setup and synthetic data

```powershell
docker compose --env-file backend\.env up -d --wait db

cd backend
uv sync
uv run alembic upgrade head
uv run python -m app.scripts.seed_database             # demo patient + fictional clinician
uv run python -m app.scripts.seed_synthetic_patients   # 50 synthetic patients, repeat-safe
cd ..\mcp-server
uv sync
cd ..\frontend
npm install
```

Set `DEV_CLINICIAN_USER_ID` to the `users.id` of `example.clinician@example.invalid`:

```powershell
docker compose --env-file backend\.env exec db psql -U clinical_app -d clinical_documentation -c "SELECT id FROM users WHERE email = 'example.clinician@example.invalid';"
```

Profiles and verification queries: [docs/synthetic-data.md](docs/synthetic-data.md).

## Run each service (separate terminals)

```powershell
# 1. MCP server: port 8001
cd mcp-server; uv run python main.py

# 2. Backend: port 8000
cd backend; uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# 3. Frontend: port 5173
cd frontend; npm run dev
```

Open http://localhost:5173. Health: `http://localhost:8000/api/health`; MCP status:
`http://localhost:8000/api/dev/mcp/status`; API docs: `http://localhost:8000/docs`.

## Run the tests

```powershell
cd backend;    uv run pytest      # includes live end-to-end tests (starts its own MCP server on the _test DB)
cd mcp-server; uv run pytest
cd frontend;   npm test
cd backend;    uv run python -m tests.evaluation_scenarios   # evaluation results table
```

Latest results (2026-11-26): backend 368 passed (+3 opt-in live tests, 371 with them),
MCP server 80 passed, frontend 72 passed. Details and scenario tables: [docs/testing.md](docs/testing.md).

## Documentation

| Document | Contents |
|---|---|
| [docs/architecture.md](docs/architecture.md) | Components, workflows, MCP, approval flow, checkpoints, tracing |
| [docs/database.md](docs/database.md) | Tables, fields, relationships, foreign keys, approval and audit data |
| [docs/medications.md](docs/medications.md) | Medication extraction, allergy checks, review, MCP persistence, history |
| [docs/api.md](docs/api.md) | Endpoints, examples, errors, workflow resume behaviour |
| [docs/security.md](docs/security.md) | Security and privacy review and findings |
| [docs/testing.md](docs/testing.md) | Commands, scenarios, actual results, known gaps |
| [docs/demo.md](docs/demo.md) | Demonstration script and interview walkthrough |
| [docs/synthetic-data.md](docs/synthetic-data.md) | Synthetic dataset |
| [backend/README.md](backend/README.md), [mcp-server/README.md](mcp-server/README.md), [frontend/README.md](frontend/README.md) | Component details |

## Known limitations

- **No authentication or authorisation.** One configured development clinician; the MCP
  server trusts the user ID the backend sends. Not suitable for real patient data.
- **Lexical guardrails.** Evidence matching compares words, numbers, and cues. It does
  not understand clinical meaning: faithful paraphrases may be flagged, and meaning-level
  errors that reuse the same words can be missed. Clinician review is the control.
- **Real LLM output quality is not evaluated.** Tests use a deterministic mock
  generator and fixed drafts.
- Workflow checkpoints (PostgreSQL mode) contain clinical text, with no retention policy
  or expiry. The default in-memory mode loses paused workflows on restart.
- The resume lock is per backend process; there is no multi-instance coordination.
- A consultation can hold more than one pending follow-up request, each separately
  approved.
- No browser-level end-to-end tests.
- **Not an e-prescribing system.** Medication changes are documentation records only.
  The allergy cross-check uses a small fixed drug-class table, and drug interactions are
  not checked (no verified data source).

See [docs/security.md](docs/security.md) for the work required before production use.
