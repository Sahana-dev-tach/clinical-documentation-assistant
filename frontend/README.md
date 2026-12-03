# ⚛️ Frontend

[← Back to README](../README.md) · [All docs](../docs/README.md)

> [!NOTE]
> **At a glance:** a React 19 app built with Vite and plain CSS (no UI framework). It talks
> **only** to the FastAPI backend. It never calls the MCP server or the database, and it never
> generates clinical content itself.

---

## 🚀 Run it

```powershell
cd frontend
Copy-Item .env.example .env
npm install
npm run dev          # http://localhost:5173
```

`.env` must set the backend address (there's no built-in default):

```dotenv
VITE_API_BASE_URL=http://localhost:8000
```

> [!WARNING]
> `VITE_` variables are bundled into browser code, so anyone using the app can see them.
> **Never put API keys or other secrets here.**

**Troubleshooting:**

| You see | It means |
|---|---|
| *Frontend not configured* | `.env` is missing |
| *Backend unreachable* | The backend isn't running at that address. Start it, then click **Retry**. |
| Sign-in problems on `127.0.0.1:5173` | The session cookie isn't sent there. Use **`localhost:5173`**. |

Vite restarts itself when `.env` changes; refresh the browser afterwards. Start the backend by
following [backend/README.md](../backend/README.md). The backend allows
`http://localhost:5173` and `http://127.0.0.1:5173` (`CORS_ORIGINS`).

---

## 🖥️ Screens

| Screen | What it does | Backend calls |
|---|---|---|
| 🔑 **Sign in** | Email and password. No sign-up. Restores the session after a reload. | `POST /api/auth/login`, `GET /api/auth/me`, `POST /api/auth/logout` |
| 📊 **Dashboard** | Summary cards, recent consultations, patient list with search and filters, the selected patient's record, note and follow-up status badges | `GET /api/consultations`, `GET …/patient-record` |
| 📝 **Consultation** | Transcript input, patient context, start the note, review (read-only citations), edit, medication review, approve or reject, follow-up decision after signing | `POST …/workflows/note`, `POST /api/workflows/{id}/resume`, `GET /api/workflows/{id}` |
| 📆 **Follow-up request** | Clinician-entered follow-up details, review, edit, approve or reject, request status | `POST …/workflows/follow-up`, then resume |
| ⏳ **Pending follow-ups** | View-only list of requests waiting to be scheduled | `GET /api/follow-up-requests` |

## 📁 Layout

| Path | Purpose |
|---|---|
| `src/services/api.js` | The only place that calls the backend: base URL, cookies, CSRF header, timeouts, error messages |
| `src/services/threadStore.js` | Keeps workflow thread IDs (and nothing else) in `sessionStorage` |
| `src/hooks/useWorkflow.js` | Start, resume and refresh one paused LangGraph workflow |
| `src/pages/` | Login, Dashboard, Consultation, Follow-up, Pending follow-ups |
| `src/components/` | Header, sidebar, review panel, note view and editor, medication review, follow-up form and decision, messages |
| `src/utils/` | Transcript-to-segments helper and display text for backend codes |

---

## ✅ How review works

```mermaid
flowchart LR
    A[Start workflow] --> B["Backend drafts + checks<br/>status: awaiting_review"]
    B --> C{"Doctor reviews:<br/>tick findings + confirm"}
    C -->|edit| B
    C -->|approve| D[Saved]
    C -->|reject| E[Rejected]
    B -.->|block| F["Stopped:<br/>start again"]
```

1. Starting a workflow returns a `thread_id`. The backend has drafted (notes only), checked the
   draft, and paused at doctor review.
2. The page shows the backend's rendered content and its guardrail report (`pass` /
   `needs_review` / `block`). **Approve and save** stays disabled until every `needs_review`
   finding is ticked and the doctor confirms review. The backend checks all of this again.
3. Approve, edit and reject go to `POST /api/workflows/{thread_id}/resume`. Edits are checked
   again by the backend and come back for a fresh review.
4. A `block` ends the workflow. Nothing can be approved, so start a new one.
5. **Citations are read-only.** The editor never creates or changes one: an edited statement
   keeps its original citation, so the backend checks the new wording against it.
6. **Only thread IDs are stored in the browser,** so a refresh can reload a paused workflow.
   Transcripts and drafts stay in memory. The session cookie is HttpOnly, and the CSRF token is
   kept in memory only.

> A follow-up request is a request for scheduling, **never a confirmed appointment**.

---

## 🧪 Tests

```powershell
npm test             # Vitest + Testing Library (jsdom); fetch is always mocked
npm run build        # production build
```

> [!TIP]
> On Windows, run Vitest from the upper-case drive path (`C:\…`). From a lower-case `c:\`
> folder, every file fails with "failed to find the current suite".
