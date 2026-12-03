# 🔌 API reference

[← Back to README](../README.md) · [All docs](README.md)

> [!NOTE]
> **Base URL:** `http://localhost:8000` · **Interactive docs:** http://localhost:8000/docs
> All examples use fictional data.

## Quick map

| Area | Endpoints |
|---|---|
| 🔑 [Sign-in](#-sign-in) | `POST /api/auth/login` · `GET /api/auth/me` · `POST /api/auth/logout` |
| 💓 [Health](#-health-and-mcp-status) | `GET /api/health` · `/api/dev/mcp/*` (development only) |
| 📋 [Dashboard and records](#-dashboard-and-patient-records) | `GET /api/consultations` · `GET /api/follow-up-requests` · `GET …/patient-record` |
| 🔄 [Workflows](#-workflows) | `POST …/workflows/note` · `POST …/workflows/follow-up` · `POST /api/workflows/{id}/resume` · `GET /api/workflows/{id}` |
| ✅ [Follow-up decision](#no-follow-up-needed) | `POST /api/consultations/{id}/follow-up-not-needed` |
| 🧩 [Single-call endpoints](#-single-call-endpoints-older) | `…/clinical-note/validate` · `…/approve` and follow-up equivalents |

---

## 🔑 Sign-in

Every clinical endpoint needs a **signed-in clinician**. Full details:
[authentication.md](authentication.md).

| How it works | |
|---|---|
| Session | `POST /api/auth/login` sets an **HttpOnly** cookie (`clinical_session`) that the browser sends automatically. |
| CSRF | Every `POST` / `PUT` / `PATCH` / `DELETE` must send the session's token in an `X-CSRF-Token` header. |
| Development shortcut | Requests **without** a cookie can act as a configured development clinician (`DEV_CLINICIAN_IDENTITY_ENABLED=true` + `DEV_CLINICIAN_USER_ID`), for scripts and tests. Never used when `APP_ENV=production`. |

### `POST /api/auth/login`

```json
{"email": "example.clinician@example.invalid", "password": "…"}
```

Response (plus the `Set-Cookie` header):

```json
{"user": {"id": "…", "name": "Dr Example Clinician", "email": "example.clinician@example.invalid",
          "role": "clinician"},
 "csrf_token": "…"}
```

| Status | Meaning |
|---|---|
| `401` | Email or password is incorrect (one generic message) |
| `403` | The account doesn't have clinician access |
| `429` | 5 failed attempts for this email → wait 15 minutes |
| `503` | Database unreachable |

### `GET /api/auth/me`

Returns the same `{user, csrf_token}` for the current session, used after a page reload.
`401` when there's no valid session.

### `POST /api/auth/logout`

Ends the session and clears the cookie. Needs the CSRF header. Returns `204`.

### Errors on clinical endpoints

| Status | Message |
|---|---|
| `401` | "Please sign in." / "Your session has expired. Please sign in again." |
| `403` | "Missing or invalid CSRF token." / "This account does not have clinician access." |

---

## 💓 Health and MCP status

| Method | Path | Returns |
|---|---|---|
| GET | `/api/health` | `{"status": "ok", "message": "Backend is running."}` |
| GET | `/api/dev/mcp/status` | `{"status": "connected", "tool_count": 10}` |
| GET | `/api/dev/mcp/tools` | Tool names and descriptions |
| POST | `/api/dev/mcp/health-check` | Calls the non-clinical `health_check` tool |

The `/api/dev/…` routes exist only when `MCP_DEV_ENDPOINTS_ENABLED=true`, and never in
production.

---

## 📋 Dashboard and patient records

### `GET /api/consultations`

The current clinician's consultations, newest first, read directly from PostgreSQL. No
allergies, medications or conditions are included.

```json
[{
  "consultation_id": "8f0c…",
  "status": "completed",
  "started_at": "2026-03-02T09:00:00+00:00",
  "saved_note_count": 0,
  "latest_follow_up_status": null,
  "pending_follow_up_count": 0,
  "patient": {"id": "1b2d…", "reference_code": "SYNTHETIC-PT-008",
              "given_name": "Hazel", "family_name": "Testwood", "date_of_birth": "1984-05-11"}
}]
```

Errors: `503` database unreachable.

### `GET /api/follow-up-requests?status=pending_scheduling`

The current clinician's follow-up requests with one status, newest first. Read-only and
not audited. Used by the **Pending follow-ups** screen.

- `status` defaults to `pending_scheduling`. Any status from the `follow_up_requests` list
  is accepted; an unknown value is `422`.
- One entry per request, so a patient with several requests appears several times.

```json
[{
  "follow_up_request_id": "0c6f…",
  "status": "pending_scheduling",
  "follow_up_type": "routine review",
  "clinical_reason": "Review in 4 weeks if the pain persists",
  "requested_interval_value": 4,
  "requested_interval_unit": "weeks",
  "patient_response": "accepted",
  "created_at": "2026-11-26T10:00:00+00:00",
  "consultation": {"consultation_id": "8f0c…", "status": "completed",
                   "started_at": "2026-11-26T09:00:00+00:00",
                   "patient": {"id": "1b2d…", "reference_code": "SYNTHETIC-PT-002", "…": "…"}}
}]
```

Errors: `401` not signed in, `422` unknown status, `503` database unreachable. Nothing
here schedules or changes a request.

### `GET /api/consultations/{consultation_id}/patient-record?patient_id={uuid}`

The patient record, through the MCP `get_patient_record` tool. Allowed only when the
consultation belongs to this patient **and** to this clinician. Every read and every
denial is audited.

```json
{
  "patient": {"id": "1b2d…", "reference_code": "SYNTHETIC-PT-008", "given_name": "Hazel",
              "family_name": "Testwood", "date_of_birth": "1984-05-11"},
  "allergies": {"information_status": "available", "items": [
    {"status": "known_allergy", "substance": "Penicillin", "reaction": "Rash", "severity": "moderate"}]},
  "current_medications": {"information_status": "available", "items": [
    {"name": "Cetirizine", "dose": "10 mg", "route": "oral", "frequency": "once daily",
     "status": "current", "started_on": null, "ended_on": null}]},
  "medical_conditions": {"information_status": "available", "items": [
    {"name": "Allergic rhinitis", "status": "active"}]}
}
```

Each medication also carries its `id`, `strength`, `duration` and
`source_consultation_id`, and there is a `medication_history` list of past medications.

| Status | Meaning |
|---|---|
| `403` | Not available for this clinician or consultation (also returned for an unknown patient or consultation) |
| `422` | Invalid UUID |
| `503` / `504` | MCP unavailable / timed out |

---

## 🔄 Workflows

A workflow runs until it needs the doctor, then **pauses**. The doctor's decision resumes it.

```mermaid
flowchart LR
    A["POST …/workflows/note<br/>or …/follow-up"] --> B{{"status:<br/>awaiting_review"}}
    B -->|"POST /resume<br/>approve"| C[saved]
    B -->|"POST /resume<br/>edit"| B
    B -->|"POST /resume<br/>reject"| D[rejected]
    A -.->|BLOCK| E[blocked]
    A -.->|error| F[failed]
```

### Start a note: `POST /api/consultations/{consultation_id}/workflows/note`

Runs input checks → patient record via MCP → context checks → OpenAI draft → output
guardrails → **pauses for review**. Nothing is approved or saved.

```json
{
  "patient_id": "1b2d…",
  "source_segments": [
    {"id": "s1", "text": "Patient reports a sore throat for two days."},
    {"id": "s2", "text": "Throat examination shows mild redness."}
  ]
}
```

| Field | Rules |
|---|---|
| `source_segments` | Up to 200 items. Unknown fields are rejected. |
| `id` | Matches `^[A-Za-z0-9_-]{1,64}$` and must not start with `record.` |
| `text` | 1–20,000 characters after trimming |

Response (a **workflow view**):

```json
{
  "thread_id": "note:c3e08147-f1fb-4e69-ba09-ceb5d43bca07",
  "workflow_type": "note",
  "status": "awaiting_review",
  "report": {
    "decision": "needs_review",
    "findings": [{"code": "POSSIBLE_PROMPT_INJECTION", "severity": "needs_review",
                  "field_path": "sources[3]", "id": "4be1f0a9c2d36e71",
                  "message": "Text resembles instructions to an AI system; review before relying on it."}]
  },
  "draft": {"presenting_complaint": {"status": "documented", "statements": ["…"]}, "…": "…"},
  "content": {"presenting_complaint": "Sore throat for two days",
              "allergies": "Not documented in this consultation.", "…": "…"}
}
```

- `draft` is the structured, evidence-cited draft. An **edit** sends this shape back.
- `content` is the exact text the clinician approves and the MCP server hashes.

If the consultation already has a signed note, this returns **409** `{"code": "note_locked"}`.

### Start a follow-up: `POST /api/consultations/{consultation_id}/workflows/follow-up`

The same `patient_id` and `source_segments`, plus the clinician's follow-up details:

```json
{
  "patient_id": "1b2d…",
  "source_segments": [{"id": "s3", "text": "Plan to review in 2 weeks if symptoms persist."}],
  "follow_up": {
    "follow_up_type": "routine review",
    "requested_interval_value": 2,
    "requested_interval_unit": "weeks",
    "clinical_reason": "Review in 2 weeks if symptoms persist",
    "patient_response": "accepted",
    "provenance": "clinician_authored",
    "evidence": [{"source_id": "s3", "quote": "review in 2 weeks if symptoms persist"}]
  }
}
```

The view always includes `"appointment_confirmed": false`.

### Decide: `POST /api/workflows/{thread_id}/resume`

```json
{"action": "approve", "review_confirmed": true, "acknowledged_finding_ids": ["4be1f0a9c2d36e71"]}
{"action": "edit", "draft": { "…edited NoteDraft…": "" }}
{"action": "edit", "follow_up": { "…edited FollowUpDraft…": "" }}
{"action": "reject"}
```

**Rules for approving:**
1. `review_confirmed` must be `true`.
2. `acknowledged_finding_ids` must match the IDs of **all** NEEDS_REVIEW findings exactly.
3. Only `edit` may carry content. An edit is checked again and needs a fresh approval.

Saved note:

```json
{"thread_id": "note:c3e0…", "workflow_type": "note", "status": "saved",
 "approval_id": "5d1e…", "note_id": "a7c4…", "version": 1, "refusal_code": null, "…": "…"}
```

Created follow-up request:

```json
{"thread_id": "follow_up:9e2b…", "workflow_type": "follow_up", "status": "saved",
 "follow_up_request_id": "0c6f…", "follow_up_request_status": "pending_scheduling",
 "appointment_confirmed": false, "approval_id": "e41a…"}
```

### 💊 Medication changes in the note workflow

The note view also returns:

| Field | Contents |
|---|---|
| `medication_changes` | The extracted list |
| `medication_report` | Its own decision and findings |
| `medication_conflicts` | Possible allergy conflicts, with the recorded substance, reaction and severity |
| `medication_status` | After approval: `saved` / `failed` / `save_unconfirmed` |
| `medication_error_code`, `medication_result` | Error code; created / ended medication IDs |

When `medication_changes` isn't empty, approving also needs:

```json
{"action": "approve", "review_confirmed": true, "acknowledged_finding_ids": [],
 "medications_confirmed": true, "acknowledged_medication_finding_ids": ["…"]}
```

An edit may carry `medication_changes` (the full edited list; leaving an item out rejects
it). Extra refusal codes: `MEDICATION_REVIEW_NOT_CONFIRMED`, `MEDICATION_BLOCKING_FINDINGS`,
`MEDICATION_ACKNOWLEDGEMENT_MISMATCH`. See [medications.md](medications.md).

### Check: `GET /api/workflows/{thread_id}`

Returns the current view of your own workflow (used after a page refresh).

### No follow-up needed

`POST /api/consultations/{consultation_id}/follow-up-not-needed` records that a signed
note's follow-up plan needs no request. It takes a fixed reason code: `arranged_elsewhere`,
`plan_changed` or `patient_declined`. See
[architecture.md](architecture.md#follow-up-after-signing).

---

## 📖 Statuses and codes

| `status` | Meaning |
|---|---|
| `awaiting_review` | ⏸ Paused for the doctor. `refusal_code` explains why the last decision couldn't go ahead. |
| `blocked` | ⛔ A BLOCK finding stopped it. Nothing was approved or saved. Start again with corrected input. |
| `rejected` | ↩️ The doctor rejected it. Nothing was saved. |
| `saved` | ✅ Saved / created, confirmed by the MCP server or by the used-up approval. |
| `failed` | ❌ Stopped with an `error_code`. Nothing was saved. |
| `save_unconfirmed` | ❓ The save failed in a way that leaves the result unknown (`save_outcome_unknown`). **Not** reported as saved and **not** retried. Check the database or dashboard before doing anything else. |

<details>
<summary><b>All <code>refusal_code</code> and <code>error_code</code> values</b></summary>

**`refusal_code`:** `REVIEW_NOT_CONFIRMED`, `ACKNOWLEDGEMENT_MISMATCH`,
`BLOCKING_FINDINGS`, `INVALID_REVIEW` (malformed decision), `INVALID_EDIT` (edited content
failed schema checks), plus the medication codes above.

**`error_code`:** `record_unavailable`, `mcp_unavailable`, `mcp_error`,
`audit_unavailable`, `approval_failed`, `save_rejected`, `save_outcome_unknown`,
`note_locked`, and the generation codes `generation_timeout`, `generation_rate_limited`,
`generation_invalid_response`, `generation_incomplete`, `generation_refused`,
`generation_auth_failed`, `generation_request_rejected`, `generation_service_error`,
`generation_not_configured`, `generation_failed`.

</details>

**HTTP errors for workflows:**

| Status | Meaning |
|---|---|
| `401` | Not signed in |
| `403` | Another clinician's workflow |
| `404` | Unknown thread |
| `409` | Not waiting for review (finished, blocked, rejected, unconfirmed), already being processed, or note locked |
| `422` | Invalid body |

## ⏯️ Resume behaviour

- Pausing uses LangGraph `interrupt()`. The checkpointer saves state after every step.
- With `WORKFLOW_CHECKPOINTER=postgres`, a paused workflow survives a backend restart. With
  the default in-memory mode, it's lost.
- **One resume at a time per thread** (an in-process lock). A second resume at the same
  time gets `409`. The lock is per backend process.
- A finished workflow (saved, blocked, rejected, failed, save_unconfirmed) can't be resumed,
  and a save is never retried automatically.
- Thread IDs never expire. There is no time limit on checkpoints.

---

## 🧩 Single-call endpoints (older)

These run the same guardrails, approval gate and MCP tools in **one request, without
LangGraph**. The React app uses the workflow endpoints instead.

| Endpoint | Effect |
|---|---|
| `POST /api/consultations/{id}/clinical-note/validate` | Run guardrails. Writes nothing. |
| `POST /api/consultations/{id}/clinical-note/approve` | Guardrails → gate → MCP approve → save |
| `POST /api/consultations/{id}/follow-up-request/validate` | Run follow-up guardrails |
| `POST /api/consultations/{id}/follow-up-request/approve` | Guardrails → gate → MCP approve → create (`pending_scheduling`) |

When the gate refuses, the approve endpoints return `409` with `refusal_code`, `message`
and `report`.
