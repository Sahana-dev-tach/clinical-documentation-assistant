# 🎬 Demo script

[← Back to README](../README.md) · [All docs](README.md)

> [!NOTE]
> **About 10 minutes, synthetic data only.** Generating a note calls the real OpenAI API
> with a fictional transcript, so `OPENAI_API_KEY` and `OPENAI_MODEL` must be set in
> `backend\.env`.

**What you'll show:**
① sign in → ② find a patient → ③ generate a note → ④ see the safety checks →
⑤ edit and approve → ⑥ verify in the database → ⑦ create a follow-up request

---

## 0. Start the app

Four PowerShell terminals, from the repository root:

```powershell
# Terminal 1: database, migrations and synthetic data (first time only)
docker compose --env-file backend\.env up -d --wait db
cd backend
uv sync
uv run alembic upgrade head
uv run python -m app.scripts.seed_database
uv run python -m app.scripts.seed_synthetic_patients     # a second run prints "nothing was inserted"
uv run python -m app.scripts.set_password --email example.clinician@example.invalid --name "Dr Example Clinician"

# Terminal 2: MCP server (port 8001)
cd mcp-server; uv sync; uv run python main.py

# Terminal 3: backend (port 8000)
cd backend; uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# Terminal 4: frontend (port 5173)
cd frontend; npm install; npm run dev
```

✅ **Check:** `Invoke-RestMethod http://127.0.0.1:8000/api/dev/mcp/status` returns
`status: connected, tool_count: 10` (when `MCP_DEV_ENDPOINTS_ENABLED=true`).

---

## 1. Sign in and look at the dashboard

1. Open **http://localhost:5173** (use `localhost`, so the sign-in cookie works) and sign in
   as `example.clinician@example.invalid`. *Point out:* there's no sign-up page, the
   password is stored as an Argon2id hash, and the session cookie can't be read by JavaScript
   ([authentication.md](authentication.md)).
2. The summary cards (patients, consultations, signed notes, follow-ups pending scheduling)
   are computed from `GET /api/consultations`, which reads PostgreSQL. **No made-up
   numbers.**

## 2. Open a patient

3. Search for `SYNTHETIC-PT-001` (the *confirmed allergies* profile) and open it. The record
   (penicillin and latex allergies, cetirizine, allergic rhinitis) is loaded through MCP
   `get_patient_record`, and **the read is audited**.

## 3. Generate a note

4. Open the consultation workspace and paste a fictional transcript:
   > Patient reports a sore throat for two days. Throat examination shows mild redness.
   > Plan to review in 2 weeks if symptoms persist.
5. Generate the note. The backend checks the input, reads the record, checks the context,
   calls OpenAI and runs the output guardrails, then **pauses** at `awaiting_review`.
   **Nothing has been saved yet.**

## 4. Show the safety checks

6. Walk through the findings panel. Each finding has a code, a severity (BLOCK /
   NEEDS_REVIEW) and a fixed message. **It never contains clinical text.**

## 5. Edit and approve

7. Edit one statement, for example the assessment wording. The edit is **checked again**
   before it can be approved.

> [!TIP]
> **To show the checks catching an edit:** change "two days" to "two weeks". Your edit
> counts as clinician-written, so `TIME_UNIT_NOT_SUPPORTED` appears as NEEDS_REVIEW (the
> same mistake written by the AI would be a BLOCK).
> **To show a BLOCK:** change the allergies section to "No known allergies". PT-001 has
> recorded allergies, so `ABSENCE_CONFLICTS_WITH_RECORD` blocks it whoever wrote it. Start a
> new workflow to continue the demo.

8. With a clean draft, tick the confirmation, acknowledge each NEEDS_REVIEW finding, and
   approve. The status becomes **saved**, with a version number.

## 6. Verify in PostgreSQL

9. Run these in psql (or pgAdmin):

```powershell
docker compose --env-file backend\.env exec db psql -U clinical_app -d clinical_documentation -c "SELECT n.id, n.version, a.purpose, a.consumed_at IS NOT NULL AS consumed FROM clinical_notes n JOIN approvals a ON a.clinical_note_id = n.id ORDER BY n.created_at DESC LIMIT 1;"
docker compose --env-file backend\.env exec db psql -U clinical_app -d clinical_documentation -c "SELECT action, outcome, details FROM audit_events ORDER BY occurred_at DESC LIMIT 6;"
```

**Expect:**
- `clinical_note.persisted` and `clinical_note.approval_recorded`, with details holding codes
  only
- the dashboard's "Signed notes" count goes up
- the badge changes from "In progress · note pending" to **"Completed · note signed"**, and the
  consultation moves to the top of "Recent consultations"
- opening it again shows a **locked notice** instead of the transcript form

You can also show the "My patients" filters (In progress / Completed / Follow-up pending)
working together with search.

## 7. Create a separate follow-up request

10. Open the follow-up screen for the same consultation. Enter: routine review, 2 weeks,
    reason "Review in 2 weeks if symptoms persist", patient response accepted, citing the
    plan sentence.
11. Review and approve. This is a **separate approval** (purpose `follow_up_request`); the
    note's approval can't be reused for it.
12. The result shows **pending scheduling** and says no appointment was booked. Verify:

```powershell
docker compose --env-file backend\.env exec db psql -U clinical_app -d clinical_documentation -c "SELECT status, scheduled_for, requested_interval_value, requested_interval_unit FROM follow_up_requests ORDER BY created_at DESC LIMIT 1;"
```

**Expect:** `pending_scheduling`, with `scheduled_for` empty.

> [!TIP]
> **Optional reliability demo:** start a follow-up, stop the backend (Ctrl+C), start it
> again and refresh the page. With `WORKFLOW_CHECKPOINTER=postgres`, the paused workflow
> reloads and can still be approved.
