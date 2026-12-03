# 🗄️ Database

[← Back to README](../README.md) · [All docs](README.md)

> [!NOTE]
> **At a glance:** PostgreSQL 17 in Docker (host port **5433**). The schema comes from the
> SQLAlchemy 2.0 models in `backend/app/models/`, applied with Alembic migrations in
> `database/migrations/` (current head **`e5a8c3d2f1b4`**). Every table has a UUID primary
> key `id`, except `user_sessions`, whose key is the token hash.

A separate **`langgraph`** schema holds paused workflows when `WORKFLOW_CHECKPOINTER=postgres`.
LangGraph creates it, not Alembic.

---

## How the tables connect

```mermaid
erDiagram
    users ||--o{ user_sessions : "signs in"
    users ||--o{ consultations : "runs"
    patients ||--o{ consultations : "attends"
    patients ||--o{ allergies : has
    patients ||--o{ medications : takes
    patients ||--o{ medical_conditions : has
    consultations ||--o{ clinical_notes : produces
    consultations ||--o{ follow_up_requests : "may request"
    consultations ||--o{ approvals : "needs"
    approvals |o--o| clinical_notes : "used by"
    approvals |o--o| follow_up_requests : "used by"
    users ||--o{ audit_events : "acts in"
```

- `clinical_notes.author_id`, `follow_up_requests.requested_by_user_id` and
  `approvals.approving_user_id` also point to `users`.
- `audit_events` links to a user, patient and consultation optionally. Those links are set to
  `NULL` if the row they point to is deleted, so audit history outlives the records.

---

## Tables

**Bold** = required (NOT NULL).

| Table | Columns | Rules |
|---|---|---|
| 👤 `users` | **email**, **display_name**, password_hash, **role**, **is_active**, timestamps | `email` unique. `role` is clinician / scheduler / admin. `password_hash` is Argon2id. NULL means the user can't sign in until a password is set. |
| 🔑 `user_sessions` | **token_hash** (key), **user_id**, **csrf_token**, **created_at**, **last_seen_at**, **expires_at** | Only a SHA-256 of the session token is stored, so a database leak doesn't reveal usable cookies. |
| 🧑 `patients` | **reference_code**, **given_name**, **family_name**, date_of_birth, timestamps | `reference_code` unique |
| ⚠️ `allergies` | **patient_id**, **status**, substance, reaction, severity | Status is unknown / not_documented / no_known_allergies / known_allergy. `known_allergy` needs a substance. At most one non-`known_allergy` summary row per patient. |
| 💊 `medications` | **patient_id**, **name**, strength, dose, route, frequency, duration, **status**, started_on, ended_on, consultation_id, prescribed_by_user_id, approval_id, replaces_medication_id, ended_in_consultation_id | Status is current / historical / unknown. The last five columns are set only by approved medication changes ([medications.md](medications.md)). |
| 🩺 `medical_conditions` | **patient_id**, **name**, **status** | Status is active / resolved / unknown |
| 📅 `consultations` | **patient_id**, **clinician_id**, **started_at**, ended_at, **status**, follow_up_not_needed_reason, follow_up_not_needed_at | Status is scheduled / in_progress / completed / cancelled. The two follow-up columns are set together, with the reason arranged_elsewhere / plan_changed / patient_declined. |
| 📝 `clinical_notes` | **consultation_id**, **author_id**, **version**, **content** (canonical JSON of the 9 sections), **created_at** | `version > 0`. `(consultation_id, version)` unique. |
| 📆 `follow_up_requests` | **consultation_id**, **requested_by_user_id**, **description**, **status**, scheduled_for, follow_up_type, requested_interval_value, requested_interval_unit, patient_response | Status is pending_approval / approved / pending_scheduling / scheduled / rejected / cancelled. `scheduled_for` is set **only** when `scheduled`. Interval value > 0, and value and unit are both set or both empty. `patient_response` is empty or `accepted`. |
| ✅ `approvals` | **consultation_id**, **approving_user_id**, **decision**, **decided_at**, **approved_content_hash**, approved_version, **purpose**, consumed_at, clinical_note_id, follow_up_request_id, comments | See [Approval rules](#approval-rules) below. |
| 📋 `audit_events` | actor_user_id, **actor_type**, **actor_identifier**, **action**, **record_type**, **record_id**, patient_id, consultation_id, **occurred_at**, **outcome**, correlation_id, details (JSONB) | actor_type is doctor / administrator / system / service. Outcome is success / failure / unknown. |

### Approval rules

- `decision` is approved / rejected.
- `purpose` is `clinical_note` / `follow_up_request` / `medication_changes`.
- The hash is 64 characters (SHA-256 hex).
- `clinical_note` approvals need `approved_version > 0`.
- The target column must match the purpose.
- `consumed_at` is set **if and only if** the matching target is set.
- `follow_up_request_id` is unique.

### Allergy status is explicit

An **empty** allergy list is *not* evidence of "no known allergies". Only a recorded
`no_known_allergies` row means that. Each note version is its own row, and an approved
follow-up request is *not* an appointment.

---

## Foreign keys

| From | To | On delete |
|---|---|---|
| allergies / medications / medical_conditions `.patient_id` | patients | RESTRICT |
| consultations `.patient_id` / `.clinician_id` | patients / users | RESTRICT |
| clinical_notes `.consultation_id` / `.author_id` | consultations / users | RESTRICT |
| follow_up_requests `.consultation_id` / `.requested_by_user_id` | consultations / users | RESTRICT |
| approvals `.consultation_id` / `.approving_user_id` | consultations / users | RESTRICT |
| approvals `.clinical_note_id` / `.follow_up_request_id` | clinical_notes / follow_up_requests | RESTRICT |
| medications `.consultation_id` / `.ended_in_consultation_id` | consultations | RESTRICT |
| medications `.prescribed_by_user_id` / `.approval_id` / `.replaces_medication_id` | users / approvals / medications | RESTRICT |
| audit_events `.actor_user_id` / `.patient_id` / `.consultation_id` | users / patients / consultations | SET NULL |
| user_sessions `.user_id` | users | CASCADE |

**Why RESTRICT?** Clinical history can't be removed by deleting a parent row. Sessions are the
exception: deleting a user removes their sessions.

---

## Approvals and audit data

- **Approvals:** `approve_clinical_note`, `approve_follow_up_request` and
  `approve_medication_changes` create a row with `consumed_at = NULL`. The save tool sets
  `consumed_at` and the target in the **same transaction** as the insert, so each approval is
  used at most once. After an uncertain save, the backend reads exactly this pair to find out
  what happened.
- **Audit events** are written by the MCP server only. Examples: `patient_record.read`,
  `patient_record.access_denied`, `clinical_note.approval_recorded`,
  `clinical_note.approval_refused`, `clinical_note.persisted`, `clinical_note.locked`,
  `clinical_note.save_failed`, `consultation.completed`, `follow_up.approval_recorded`,
  `follow_up_request.created`, `follow_up_request.already_scheduled`,
  `follow_up.not_needed_recorded`, and the workflow events `workflow.started` /
  `workflow.blocked` / `workflow.rejected` / `workflow.medication_rejected`.
- **`details`** holds allowlisted codes and IDs only (for example `auth_mode: development`,
  `workflow_type`), never names, transcripts or note text. The end-to-end test checks this.
- **Success** audit rows are written in the same transaction as the clinical write, so they roll
  back together. **Failure** audit rows are written in a separate transaction after the
  rollback, so if the database itself is down, the failure can't be audited.

---

## Synthetic data snapshot

Read from the development database on 2026-11-26, before sign-in was added:

| Table | Rows |
|---|---|
| users | 1 (`example.clinician@example.invalid`) |
| patients | 51 (50 `SYNTHETIC-PT-*` + `SYNTHETIC-DEMO-001`) |
| consultations | 61 |
| allergies | 58 |
| medications | 75 |
| medical_conditions | 56 |
| clinical_notes / approvals / follow_up_requests | 1 / 1 / 0 (from earlier manual testing) |
| audit_events | 94 |

Integrity checks on that database found 0 orphaned rows, 0 duplicate reference codes and 0
duplicate consultations, and every user email ends in `example.invalid`. Re-running both seed
scripts inserted nothing. Profiles: [synthetic-data.md](synthetic-data.md).

---

## Working with migrations

Run these from `backend/`. The app never creates tables on startup.

```powershell
uv run alembic upgrade head                                     # apply all migrations
uv run alembic revision --autogenerate -m "Describe the change" # after changing a model
```

Always review an autogenerated script before applying it. Revision files live in
`database/migrations/versions/`. The Alembic environment is `database/migrations/env.py`,
with settings in `backend/alembic.ini`.
