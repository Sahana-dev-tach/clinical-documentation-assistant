# Frontend

React application built with Vite (plain CSS, no UI framework). It talks only to the
FastAPI backend; it never calls the MCP server or the database, and it never generates
clinical content itself.

## Configure and run

Use Windows PowerShell:

```powershell
cd frontend
Copy-Item .env.example .env
npm install
npm run dev          # http://localhost:5173
```

The local `.env` sets `VITE_API_BASE_URL` to the backend base URL (required; there is
no built-in default):

```dotenv
VITE_API_BASE_URL=http://localhost:8000
```

The backend runs on port 8000 and allows `http://localhost:5173` and
`http://127.0.0.1:5173` (`CORS_ORIGINS`). Vite restarts itself when `.env` changes;
refresh the browser afterwards. If the header shows *Frontend not configured*, `.env`
is missing; *Backend unreachable* means the backend is not running at that URL (use
**Retry** once it is). Vite-prefixed variables are bundled into browser code, so do not
put API keys or other secrets there.

Start the backend separately by following [backend/README.md](../backend/README.md).
The clinical screens need the backend's development clinician identity enabled; this is
**not** authentication. There is no login screen and no production authentication.

## Tests

```powershell
npm test             # Vitest + Testing Library (jsdom); fetch is always mocked
```

## Screens

| Screen | What it does | Backend endpoints |
|---|---|---|
| Doctor dashboard | Summary counts, recent consultations, patient list and search, selected patient's record (allergies, medications, history), saved-note and follow-up status, open a consultation | `GET /api/consultations`, `GET /api/consultations/{id}/patient-record` |
| Consultation workspace | Transcript input, patient context, start the note workflow, review (with read-only citations) / edit / approve / reject | `POST /api/consultations/{id}/workflows/note`, `POST /api/workflows/{thread_id}/resume`, `GET /api/workflows/{thread_id}` |
| Follow-up request | Clinician-entered follow-up details, review / edit / approve / reject, request status | `POST /api/consultations/{id}/workflows/follow-up`, `POST /api/workflows/{thread_id}/resume`, `GET /api/workflows/{thread_id}` |

## Layout

| Path | Purpose |
|---|---|
| `src/services/api.js` | Central API client: base URL, timeouts, error messages, response checks |
| `src/services/threadStore.js` | Keeps workflow thread IDs (only) in `sessionStorage` |
| `src/hooks/useWorkflow.js` | Start / resume / refresh one paused LangGraph workflow |
| `src/pages/` | Dashboard, consultation workspace, follow-up request |
| `src/components/` | Layout, review panel, note view and editor, follow-up form, messages |
| `src/utils/` | Transcript-to-segments helper and display text for backend codes |

## How review works

1. Starting a workflow returns a `thread_id`; the backend has generated (notes only) and
   checked the draft and paused at doctor review (`status: "awaiting_review"`).
2. The page shows the backend's rendered content and guardrail report
   (`pass` / `needs_review` / `block`). Every `needs_review` finding must be ticked and
   the doctor must confirm review before **Approve and save** is enabled. The backend
   re-checks all of this.
3. Approve, edit, and reject are sent to `POST /api/workflows/{thread_id}/resume`.
   Edits are validated again by the backend and come back for a fresh review.
4. A `block` result ends the workflow; nothing can be approved, so start a new one.
5. Evidence citations are shown read-only. The editor never creates or changes one; an
   edited statement keeps its original citation so the backend checks the new wording.
6. Only thread IDs are kept in the browser (so a refresh can reload the paused
   workflow). Transcripts and drafts stay in memory only. With the backend's
   `WORKFLOW_CHECKPOINTER=postgres`, paused workflows also survive a backend restart.

A follow-up request is a request for scheduling, never a confirmed appointment.
