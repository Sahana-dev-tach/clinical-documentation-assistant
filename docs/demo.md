# Demonstration script

About 10 minutes, synthetic data only. Step 6 calls the real OpenAI API with a
fictional transcript, so `OPENAI_API_KEY` and `OPENAI_MODEL` must be set in
`backend\.env`.

## 1. Start the application (four PowerShell terminals, from the repository root)

```powershell
# Terminal 1: database (once), migrations and synthetic data
docker compose --env-file backend\.env up -d --wait db
cd backend
uv sync
uv run alembic upgrade head
uv run python -m app.scripts.seed_database
uv run python -m app.scripts.seed_synthetic_patients     # second run prints "nothing was inserted"

# Terminal 2: MCP server (port 8001)
cd mcp-server
uv sync
uv run python main.py

# Terminal 3: backend (port 8000)
cd backend
uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# Terminal 4: frontend (port 5173)
cd frontend
npm install
npm run dev
```

Check: `Invoke-RestMethod http://127.0.0.1:8000/api/dev/mcp/status` returns
`status: connected, tool_count: 7`.

## 2–4. Dashboard, patient selection, patient context

1. Open http://localhost:5173. Point out the **Development** badge and "Development
   identity · not a production login" in the sidebar: there is no real authentication.
2. The summary cards (patients, consultations, signed notes, follow-ups pending
   scheduling) are computed from `GET /api/consultations`, which reads PostgreSQL. There
   are no invented metrics.
3. Search for a patient with recorded allergies, for example the *confirmed allergies*
   profile, `SYNTHETIC-PT-001`. Open the patient. The record (penicillin and latex
   allergies, cetirizine, allergic rhinitis) is loaded through MCP
   `get_patient_record`, and the read is audited.

## 5–7. Consultation, note generation, guardrail findings

4. Open the consultation workspace and paste a fictional transcript, for example:
   > Patient reports a sore throat for two days. Throat examination shows mild redness.
   > Plan to review in 2 weeks if symptoms persist.
5. Generate the note. The backend runs input checks, reads the record, checks the
   context, calls OpenAI, and runs the output guardrails, then pauses at
   `awaiting_review`. Nothing has been saved yet.
6. Walk through the findings panel: each finding has a code, a severity (BLOCK /
   NEEDS_REVIEW) and a fixed message. It never contains clinical text.

## 8–10. Edit, approve, save, verify

7. Edit one statement, for example change the assessment wording. The edit is
   **validated again** before it can be approved. To show a BLOCK, change "two days" to
   "two weeks" in an AI-generated statement: `TIME_UNIT_NOT_SUPPORTED` blocks it and the
   workflow cannot be approved.
8. With a clean draft, tick the confirmation, acknowledge each NEEDS_REVIEW finding, and
   approve. Status becomes **saved**, with a version number.
9. Verify in PostgreSQL (pgAdmin or psql):

```powershell
docker compose --env-file backend\.env exec db psql -U clinical_app -d clinical_documentation -c "SELECT n.id, n.version, a.purpose, a.consumed_at IS NOT NULL AS consumed FROM clinical_notes n JOIN approvals a ON a.clinical_note_id = n.id ORDER BY n.created_at DESC LIMIT 1;"
docker compose --env-file backend\.env exec db psql -U clinical_app -d clinical_documentation -c "SELECT action, outcome, details FROM audit_events ORDER BY occurred_at DESC LIMIT 6;"
```

Expect `clinical_note.persisted` and `clinical_note.approval_recorded`, with details
containing codes only. The dashboard's "Signed notes" count goes up, the consultation's badge changes from
"In progress · note pending" to "Completed · note signed", and it moves to the top of
"Recent consultations". Use the filter buttons in "My patients" (In progress /
Completed / Follow-up pending) together with the search to find patients. Opening it again shows the locked notice instead of the transcript form.

## 11–13. Separate follow-up request

10. Open the follow-up screen for the same consultation. Enter: routine review, 2 weeks,
    reason "Review in 2 weeks if symptoms persist", patient response accepted, citing the
    plan sentence.
11. Review and approve it. This is a **separate approval** with purpose
    `follow_up_request`; the note approval cannot be reused for it.
12. The result shows status **pending scheduling** and states that no appointment was
    booked. Verify:

```powershell
docker compose --env-file backend\.env exec db psql -U clinical_app -d clinical_documentation -c "SELECT status, scheduled_for, requested_interval_value, requested_interval_unit FROM follow_up_requests ORDER BY created_at DESC LIMIT 1;"
```

Expect `pending_scheduling` with `scheduled_for` empty.

Optional reliability demo: start a follow-up, stop the backend (Ctrl+C), start it again,
refresh the page. With `WORKFLOW_CHECKPOINTER=postgres` the paused workflow is reloaded
and can be approved.

---

# Technical interview walkthrough (about 5 minutes)

**Problem.** Clinicians spend a lot of time writing consultation notes. An LLM can draft
them, but it can invent findings, drop uncertainty ("possible pneumonia" becomes
"pneumonia"), or write "no known allergies" when the allergy status is actually
unknown. The goal was a drafting assistant where the AI cannot be the one who decides
what enters the record.

**Architecture.** There are four separate processes. React talks only to FastAPI.
FastAPI orchestrates two LangGraph workflows and talks to an independent MCP server over
Streamable HTTP, using the official SDK. The MCP server is the only component that writes
clinical data to PostgreSQL. Each boundary has one job: the UI displays, the backend
validates and orchestrates, and the MCP server enforces approval and persistence.

**Note workflow.** Input checks, then a consultation-scoped record read through MCP,
context validation, the OpenAI draft, and output guardrails. The graph then pauses with
`interrupt()` for the doctor. An edit loops back through the same validator. Approval
first passes a gate (explicit confirmation, every NEEDS_REVIEW finding acknowledged by
ID, no BLOCK). Then MCP stores a SHA-256 hash of the exact content, and the save tool
re-hashes it and consumes the approval once.

**Design choices to discuss.**
- *Structured, evidence-cited drafts.* The model must return JSON matching `NoteDraft`,
  where every statement cites a source segment and quote. That makes deterministic,
  lexical checking possible, without asking another LLM to judge the first one.
- *Three-state facts.* Present, confirmed absent, unknown. An empty list is never
  treated as "none".
- *Uncertain saves.* If the save call times out, the workflow checks whether the
  approval was consumed instead of retrying, and otherwise reports `save_unconfirmed`.
  It never says "saved" without proof.
- *Privacy.* Findings, traces and audit rows carry codes and IDs, never clinical text.
  LangSmith runs go through a redacting client, and the redaction is tested.
- *Checkpoints in PostgreSQL*, so a paused review survives a backend restart. This was
  tested by killing a real process.

**Testing.** About 440 automated tests. The end-to-end suite starts a real MCP server
against a `_test` database and drives the same HTTP endpoints React uses, covering
OpenAI timeouts, hash mismatch, approval reuse, MCP outages and lost responses. An
evaluation dataset of 23 fixed scenarios found two real gaps in the evidence matcher:
changed time units and added negation. Both were fixed.

**Honest limitations.** There is no real authentication; the MCP server trusts the
backend's claimed user ID. Matching is lexical, not semantic. Checkpoints hold clinical
text without a retention policy. The quality of real LLM output is not evaluated. It is
a well-tested prototype, not a production system.
