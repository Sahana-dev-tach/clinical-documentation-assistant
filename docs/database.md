# Database

PostgreSQL 17 in Docker (`docker-compose.yml`, host port 5433). The schema is managed by
Alembic (`database/migrations/`, current head `c3a91f5e2b7d`) from the SQLAlchemy 2.0
models in `backend/app/models/`. Every table has a UUID primary key `id`. The facts below
were read from the migrated database's `information_schema` and `pg_constraint`.

A separate `langgraph` schema holds workflow checkpoints when
`WORKFLOW_CHECKPOINTER=postgres`; it is created by LangGraph, not Alembic.

## Relationships

```
users ─┬─< consultations >─ patients ─┬─< allergies
       │        │                     ├─< medications
       │        │                     └─< medical_conditions
       │        ├─< clinical_notes  (author_id → users)
       │        ├─< follow_up_requests (requested_by_user_id → users)
       │        └─< approvals (approving_user_id → users)
       │                ├── clinical_note_id     → clinical_notes      (when consumed by a note save)
       │                └── follow_up_request_id → follow_up_requests  (when consumed by a request)
       └─< audit_events (actor_user_id; patient_id; consultation_id — all SET NULL, optional)
```

## Tables

| Table | Fields (NOT NULL in bold) | Constraints |
|---|---|---|
| `users` | **email**, **display_name**, timestamps | `email` unique |
| `patients` | **reference_code**, **given_name**, **family_name**, date_of_birth, timestamps | `reference_code` unique |
| `allergies` | **patient_id**, **status**, substance, reaction, severity | status ∈ unknown / not_documented / no_known_allergies / known_allergy; `known_allergy` requires a substance; at most one non-`known_allergy` summary row per patient (partial unique index) |
| `medications` | **patient_id**, **name**, strength, dose, route, frequency, duration, **status**, started_on, ended_on, consultation_id, prescribed_by_user_id, approval_id, replaces_medication_id, ended_in_consultation_id | status ∈ current / historical / unknown. The last five columns are set only on rows written by an approved medication change ([medications.md](medications.md)) |
| `medical_conditions` | **patient_id**, **name**, **status** | status ∈ active / resolved / unknown |
| `consultations` | **patient_id**, **clinician_id**, **started_at**, ended_at, **status**, follow_up_not_needed_reason, follow_up_not_needed_at | status ∈ scheduled / in_progress / completed / cancelled. The two follow-up columns are set together when the clinician records that the signed note's follow-up plan needs no request; reason ∈ arranged_elsewhere / plan_changed / patient_declined |
| `clinical_notes` | **consultation_id**, **author_id**, **version**, **content** (canonical JSON of the 9 sections), **created_at** | `version > 0`; `(consultation_id, version)` unique |
| `follow_up_requests` | **consultation_id**, **requested_by_user_id**, **description**, **status**, scheduled_for, follow_up_type, requested_interval_value, requested_interval_unit, patient_response | status ∈ pending_approval / approved / pending_scheduling / scheduled / rejected / cancelled; `scheduled_for` set **only** when status is `scheduled`; interval value > 0 and value/unit both set or both null; patient_response null or `accepted` |
| `approvals` | **consultation_id**, **approving_user_id**, **decision**, **decided_at**, **approved_content_hash**, approved_version, **purpose**, consumed_at, clinical_note_id, follow_up_request_id, comments | decision ∈ approved / rejected; purpose ∈ clinical_note / follow_up_request / medication_changes; hash length 64 (SHA-256 hex); `clinical_note` purpose needs `approved_version > 0`; target column must match purpose; `consumed_at` is set **if and only if** the matching target is set; `follow_up_request_id` unique |
| `audit_events` | actor_user_id, **actor_type**, **actor_identifier**, **action**, **record_type**, **record_id**, patient_id, consultation_id, **occurred_at**, **outcome**, correlation_id, details (JSONB) | actor_type ∈ doctor / administrator / system / service; outcome ∈ success / failure / unknown |

## Foreign keys

| From | To | On delete |
|---|---|---|
| allergies.patient_id, medications.patient_id, medical_conditions.patient_id | patients | RESTRICT |
| consultations.patient_id | patients | RESTRICT |
| consultations.clinician_id | users | RESTRICT |
| clinical_notes.consultation_id / author_id | consultations / users | RESTRICT |
| follow_up_requests.consultation_id / requested_by_user_id | consultations / users | RESTRICT |
| approvals.consultation_id / approving_user_id | consultations / users | RESTRICT |
| approvals.clinical_note_id / follow_up_request_id | clinical_notes / follow_up_requests | RESTRICT |
| audit_events.actor_user_id / patient_id / consultation_id | users / patients / consultations | SET NULL |
| medications.consultation_id / ended_in_consultation_id | consultations | RESTRICT |
| medications.prescribed_by_user_id / approval_id / replaces_medication_id | users / approvals / medications | RESTRICT |

Twenty-one foreign keys in total (migration `c3a91f5e2b7d` added five on `medications`). `RESTRICT` means clinical history cannot be removed by
deleting a parent row; audit rows outlive the records they mention.

## Approval and audit data

- An approval row is created by `approve_clinical_note` / `approve_follow_up_request`
  with `consumed_at = NULL`. The save/create tool sets `consumed_at` and the target ID
  in the same transaction as the insert, so an approval is used at most once. The
  backend's reconciliation lookup reads exactly this pair after an uncertain save.
- Audit events are written by the MCP server only. Actions include
  `patient_record.read`, `patient_record.access_denied`, `clinical_note.approval_recorded`,
  `clinical_note.approval_refused`, `clinical_note.persisted`, `clinical_note.approval_rejected`,
  `clinical_note.save_failed`, `follow_up.approval_recorded`, `follow_up_request.created`,
  `follow_up_request.already_scheduled`, and the workflow events
  `workflow.started` / `workflow.blocked` / `workflow.rejected`.
- `details` holds allowlisted codes and identifiers only (for example `auth_mode:
  development`, `workflow_type`), never names, transcripts, or note text. The end-to-end
  test checks that no transcript or note text appears in the audit details.
- Success audit rows are written in the same transaction as the clinical write, so they
  roll back together. Failure audit rows are written in a separate transaction after
  rollback; if the database itself is down, the failure cannot be audited.

## Synthetic data (development database, read 2026-11-26)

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

Integrity checks run on that database: 0 orphaned consultations, 0 orphaned
allergy/medication/condition rows, 0 duplicate reference codes, 0 duplicate
consultations, every user email ends in `example.invalid`. Re-running both seed
scripts inserted nothing. See [synthetic-data.md](synthetic-data.md) for the profiles.
