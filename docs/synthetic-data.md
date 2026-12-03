# Synthetic development data

Everything here is invented for development and testing. Names (surnames such as
"Testwood" and "Mockford"), reference codes, and records are fictional; there are no NHS
numbers or real people. Never add real patient data to this database.

## Load the dataset

Prerequisites: PostgreSQL running and migrations applied (see `backend/README.md`).

```powershell
cd backend
uv run python -m app.scripts.seed_database             # existing demo patient + clinician
uv run python -m app.scripts.seed_synthetic_patients   # 50 synthetic patients
```

`seed_synthetic_patients` is repeat-safe: it inserts a row only when an identical row is
not already present, never deletes anything, and runs in one transaction. A second run
prints `nothing was inserted`. It is never run automatically at application startup.

First run inserts:

| Table | Rows |
|---|---|
| `patients` | 50 (`SYNTHETIC-PT-001` ... `SYNTHETIC-PT-050`) |
| `consultations` | 60 (every 5th patient has an earlier visit too) |
| `allergies` | 57 |
| `medications` | 74 |
| `medical_conditions` | 55 |

All consultations belong to the fictional development clinician
(`example.clinician@example.invalid`), so they appear on that clinician's dashboard
when `DEV_CLINICIAN_USER_ID` is set to that user's id.

## Record profiles

Patients cycle through eight profiles (patient 1 = profile 1, patient 9 = profile 1, ...):

| # | Profile | Example | What is recorded |
|---|---|---|---|
| 1 | Confirmed allergies | `SYNTHETIC-PT-001` | Penicillin and latex allergies, cetirizine, allergic rhinitis |
| 2 | No known allergies | `SYNTHETIC-PT-002` | `no_known_allergies`, paracetamol as required |
| 3 | Unknown allergy status | `SYNTHETIC-PT-003` | Allergy status `unknown`, migraine |
| 4 | Multiple medications | `SYNTHETIC-PT-004` | Four current medications and one historical, diabetes and hypertension |
| 5 | Existing conditions | `SYNTHETIC-PT-005` | Ibuprofen allergy, two inhalers, asthma, eczema, resolved appendicitis |
| 6 | No recorded history | `SYNTHETIC-PT-006` | Allergy `not_documented`; no medications or conditions |
| 7 | Incomplete record | `SYNTHETIC-PT-007` | No date of birth, no allergy row, medication without dose/route/frequency, condition status `unknown` |
| 8 | Conflicting information | `SYNTHETIC-PT-008` | Codeine allergy **and** `no_known_allergies`; sertraline recorded twice with different doses and statuses |

Profiles 3, 6, 7, and 8 are designed to exercise the guardrails: missing information
must never become a negative finding, and conflicts must be flagged for review.

## Verify in pgAdmin

1. Register a server: host `localhost`, port `5433` (or `POSTGRES_PORT`), maintenance
   database `clinical_documentation`, user `clinical_app`, password from your private
   `backend/.env` (`POSTGRES_PASSWORD`).
2. Open *Databases → clinical_documentation → Schemas → public → Tables*.
3. Open *Tools → Query Tool* and run:

```sql
-- The 50 synthetic patients
SELECT reference_code, given_name, family_name, date_of_birth
FROM patients WHERE reference_code LIKE 'SYNTHETIC-PT-%' ORDER BY reference_code;

-- Rows per table for the synthetic patients
SELECT
  (SELECT count(*) FROM patients p WHERE p.reference_code LIKE 'SYNTHETIC-PT-%') AS patients,
  (SELECT count(*) FROM consultations c JOIN patients p ON p.id = c.patient_id
     WHERE p.reference_code LIKE 'SYNTHETIC-PT-%') AS consultations,
  (SELECT count(*) FROM allergies a JOIN patients p ON p.id = a.patient_id
     WHERE p.reference_code LIKE 'SYNTHETIC-PT-%') AS allergies,
  (SELECT count(*) FROM medications m JOIN patients p ON p.id = m.patient_id
     WHERE p.reference_code LIKE 'SYNTHETIC-PT-%') AS medications,
  (SELECT count(*) FROM medical_conditions mc JOIN patients p ON p.id = mc.patient_id
     WHERE p.reference_code LIKE 'SYNTHETIC-PT-%') AS medical_conditions;

-- The conflicting-allergy patient
SELECT p.reference_code, a.status, a.substance
FROM allergies a JOIN patients p ON p.id = a.patient_id
WHERE p.reference_code = 'SYNTHETIC-PT-008';
```

With `WORKFLOW_CHECKPOINTER=postgres`, paused workflows are stored in the separate
`langgraph` schema (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`,
`checkpoint_migrations`). Those rows contain consultation text and drafts.

## Synthetic consultation transcripts

The database has no transcript table; the doctor types the transcript in the
consultation workspace. These invented transcripts are for copy-and-paste testing
(one statement per line):

**Diabetes review** (`SYNTHETIC-PT-004`, multiple medications)

```
Patient attends for review of blood sugar control.
Reports feeling well with no new symptoms.
Taking metformin 500 mg twice daily as prescribed.
Plan to review in 3 months.
```

**Cough** (`SYNTHETIC-PT-002`, no known allergies)

```
Patient reports a dry cough for three days.
No fever.
Possible viral upper respiratory tract infection.
Plan to review in 2 weeks if the cough persists.
```

**Allergy status unclear** (`SYNTHETIC-PT-003`, unknown allergy status)

```
Patient reports a headache for two days.
Patient is not sure whether they are allergic to anything.
Plan to review in 1 week if the headache continues.
```

**Conflicting information** (`SYNTHETIC-PT-008`)

```
Patient reports low mood for several weeks.
Patient says they take sertraline but is unsure of the dose.
Patient denies any allergies.
```

For a follow-up request, copy a supporting quote exactly from one line, for example
`Plan to review in 3 months` with interval 3 months.
