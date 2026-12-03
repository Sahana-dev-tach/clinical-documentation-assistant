<div align="center">

# 🩺 AI Clinical Documentation Assistant

**Turn a consultation transcript into a structured, evidence-cited clinical note,
with the clinician in control of every word that gets saved.**

![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-1.2-1C3C3C?logo=langchain&logoColor=white)
![MCP](https://img.shields.io/badge/MCP-Streamable%20HTTP-6E56CF)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-17-4169E1?logo=postgresql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)
![LangSmith](https://img.shields.io/badge/LangSmith-tracing-F5A623)

</div>

> [!IMPORTANT]
> **Documentation assistance only.** This application does not diagnose, triage, treat,
> prescribe or book appointments. Use **synthetic data only**. It is not yet ready for
> real patient data (see [Limitations](#-limitations)).

---

## 💡 The problem

Writing up consultations takes clinicians a lot of time. LLMs can draft notes quickly,
but they also make things up: they turn *"possible pneumonia"* into *"pneumonia"*, or write
*"no known allergies"* when nobody asked.

**This project lets an LLM write the first draft, while safety checks and the clinician
decide what goes into the record.**

## ✨ What it does

| | Feature | In short |
|---|---|---|
| 📝 | **Draft notes** | OpenAI writes a nine-section note. Every statement cites the transcript, and gaps stay as *"Not documented in this consultation."* |
| 🛡️ | **Guardrails** | Rule-based checks on the input, the patient record and the draft: numbers, negation, uncertainty, left/right, medications, allergies. Each result is **PASS**, **NEEDS_REVIEW** or **BLOCK**. |
| 👩‍⚕️ | **Clinician review** | The clinician edits, rejects or approves the draft. Edits are re-checked, and every NEEDS_REVIEW finding must be acknowledged. |
| 🔐 | **One-time approvals** | The MCP server saves only the exact text that was approved (SHA-256 hash). Each approval works once. |
| 💊 | **Medication changes** | New, changed and stopped medications are pulled from the transcript, checked against allergies and approved separately. *Records only: nothing is prescribed.* |
| 📅 | **Follow-up requests** | A separate workflow with its own approval. Requests are always saved as `pending_scheduling`, never as a booked appointment. |
| ⏸️ | **Pause and resume** | LangGraph workflows pause for review and can continue after a restart (PostgreSQL checkpoints). |
| 🔑 | **Clinician sign-in** | Email and password (Argon2id), HttpOnly session cookie, CSRF protection, session timeouts. |
| 📋 | **Audit trail** | Record reads, denials, approvals and saves are logged with IDs and codes, never with clinical text. |
| 🔍 | **Tracing** | Optional LangSmith tracing, with patient details removed before upload. |

## 🏗️ How it works

```mermaid
flowchart LR
    UI["⚛️ React<br/>:5173"] -->|HTTP| API["⚡ FastAPI + LangGraph<br/>:8000"]
    API -->|MCP| MCP["🧰 MCP server<br/>:8001"]
    MCP --> DB[("🐘 PostgreSQL<br/>:5433")]
    API -.->|draft only| LLM["🤖 OpenAI"]
```

- The **browser** talks only to FastAPI. It never reaches MCP or the database directly.
- Every **clinical read and write** goes through MCP tools.
- **OpenAI** only writes drafts. It has no tools and cannot approve or save anything.

**A note's journey:**

```mermaid
flowchart LR
    A[Transcript] --> B[Input checks] --> C[Patient record<br/>via MCP] --> D[OpenAI draft]
    D --> E[Guardrails] --> F{Clinician<br/>review}
    F -->|edit| E
    F -->|approve| G[MCP approval] --> H[(Saved)]
    F -->|reject| X[Discarded]
```

More detail: [docs/architecture.md](docs/architecture.md)

## 🧱 Tech stack

| Layer | Tools |
|---|---|
| **Frontend** | React 19 · Vite · plain CSS · Vitest + Testing Library |
| **Backend** | Python 3.11 · FastAPI · Pydantic v2 · LangGraph · OpenAI SDK (Responses API) · LangSmith |
| **MCP** | Official MCP Python SDK · Streamable HTTP · separate `uv` project |
| **Data** | PostgreSQL 17 (Docker) · SQLAlchemy 2.0 · psycopg 3 · Alembic |
| **Tooling** | `uv` · npm · pytest |

## 🚀 Getting started

**You need:** Docker Desktop · Python 3.11 + [uv](https://docs.astral.sh/uv/) · Node.js + npm ·
an OpenAI API key (only for generating notes; tests don't need one).
Commands are for Windows PowerShell, run from the repository root.

### 1. Configure

```powershell
Copy-Item backend\.env.example backend\.env      # then fill in your private values
Copy-Item frontend\.env.example frontend\.env
```

The backend and the MCP server both read `backend\.env`. It is git-ignored, so your keys stay
on your machine. Never put secrets in `VITE_` variables: they are bundled into browser code.

<details>
<summary><b>What goes in <code>backend\.env</code></b></summary>

| Variable | Purpose |
|---|---|
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `POSTGRES_PORT` | Docker database |
| `DATABASE_URL` | App database (`postgresql+psycopg://…`) |
| `TEST_DATABASE_URL` | Separate test database; its name must end in `_test` |
| `MCP_SERVER_URL` | `http://127.0.0.1:8001/mcp` |
| `OPENAI_API_KEY`, `OPENAI_MODEL` | Note generation (timeout, tokens, temperature and retries are optional) |
| `APP_ENV` | `development` or `production` (Secure cookies, development shortcuts off) |
| `SESSION_IDLE_MINUTES`, `SESSION_MAX_HOURS` | Sign-in session limits |
| `WORKFLOW_CHECKPOINTER` | `memory` (default) or `postgres` (survives restarts) |
| `DEV_CLINICIAN_IDENTITY_ENABLED`, `DEV_CLINICIAN_USER_ID` | Development-only identity for scripts and tests |
| `LANGSMITH_TRACING`, `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT` | Optional tracing |
| `CORS_ORIGINS` | Allowed frontend addresses |

</details>

### 2. Install, create the database and add synthetic data

```powershell
docker compose --env-file backend\.env up -d --wait db

cd backend
uv sync
uv run alembic upgrade head
uv run python -m app.scripts.seed_database             # sample patient + fictional clinician
uv run python -m app.scripts.seed_synthetic_patients   # 50 synthetic patients (safe to re-run)
uv run python -m app.scripts.set_password --email example.clinician@example.invalid --name "Dr Example Clinician"

cd ..\mcp-server; uv sync
cd ..\frontend;   npm install
```

`set_password` asks for a password (at least 12 characters) and is how you sign in.
There is no public sign-up. See [docs/authentication.md](docs/authentication.md).

### 3. Run (three terminals)

```powershell
cd mcp-server; uv run python main.py                                          # :8001
cd backend;    uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000   # :8000
cd frontend;   npm run dev                                                    # :5173
```

Open **http://localhost:5173** (use `localhost`, not `127.0.0.1`, so the sign-in cookie works).

| Useful links | |
|---|---|
| API docs | http://localhost:8000/docs |
| Health check | http://localhost:8000/api/health |

A step-by-step walkthrough of the app is in [docs/user-guide.md](docs/user-guide.md).

## 🧪 Tests

```powershell
cd backend;    uv run pytest      # unit, workflow, database and live end-to-end tests
cd mcp-server; uv run pytest
cd frontend;   npm test
cd backend;    uv run python -m tests.evaluation_scenarios   # evaluation results table
```

The tests use a mock note generator, so they need no OpenAI key and send nothing outside
your machine. Results and scenario tables: [docs/testing.md](docs/testing.md).

## 📁 Project layout

```
backend/            FastAPI app: API routes, LangGraph workflows, guardrails, sign-in, prompts
mcp-server/         Independent MCP server: tools, services, tests
frontend/           React app: pages, components, hooks
database/migrations Alembic migrations
docs/               Architecture, database, API, security, testing, user guides
docker-compose.yml  Local PostgreSQL
```

## 📚 Documentation

| Guide | What's inside |
|---|---|
| [Architecture](docs/architecture.md) | Components, workflows, MCP, approval flow, checkpoints, tracing |
| [Authentication](docs/authentication.md) | Sign-in, sessions, CSRF, creating accounts |
| [Database](docs/database.md) | Tables, relationships, approval and audit data |
| [Medications](docs/medications.md) | Extraction, allergy checks, review, history |
| [API](docs/api.md) | Endpoints, examples, errors, resuming workflows |
| [Security](docs/security.md) | Security and privacy review |
| [Testing](docs/testing.md) | Commands, scenarios, results, known gaps |
| [User guide](docs/user-guide.md) | Step-by-step walkthrough of the app |
| [Synthetic data](docs/synthetic-data.md) | The fictional patient dataset |

## 🚧 Limitations

Before it could hold real patient data, the application would need:

- **Smarter checks.** Guardrails compare words, numbers and phrases, not clinical meaning.
  They may flag a correct paraphrase or miss an error that reuses the same words.
  Clinician review is the real safeguard.
- **Real-model evaluation.** Tests use a mock generator; real LLM output quality is not measured.
- **Stronger security.** The backend → MCP connection is not authenticated yet. Failed
  sign-in counts reset on restart. There is no password reset or multi-factor sign-in.
- **Data retention.** PostgreSQL workflow checkpoints keep clinical text with no expiry.
- **Scaling.** Workflow locks are per process, so it runs as a single instance.
- **Medication safety.** Not an e-prescribing system. The allergy check uses a small fixed
  table, and drug interactions are not checked.
- **Browser tests.** There are no browser-level end-to-end tests.

See [docs/security.md](docs/security.md) for the full review.
