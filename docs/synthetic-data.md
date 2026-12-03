# 🧑‍🔬 Synthetic data

[← Back to README](../README.md) · [All docs](README.md)

> [!IMPORTANT]
> **Everything here is invented.** Names (surnames like "Testwood" and "Mockford"),
> reference codes and records are fictional. There are no NHS numbers and no real people.
> **Never add real patient data to this database.**

---

## Load it

PostgreSQL must be running with migrations applied (see the [README](../README.md#-getting-started)).

```powershell
cd backend
uv run python -m app.scripts.seed_database             # sample patient + fictional clinician
uv run python -m app.scripts.seed_synthetic_patients   # 50 synthetic patients
```

`seed_synthetic_patients` is **safe to re-run**: it inserts a row only when an identical one
isn't already there, never deletes anything, and runs in one transaction. A second run prints
`nothing was inserted`. It never runs automatically when the app starts.

**First run inserts:**

| Table | Rows |
|---|---|
| `patients` | 50 (`SYNTHETIC-PT-001` … `SYNTHETIC-PT-050`) |
| `consultations` | 60 (every 5th patient also has an earlier visit) |
| `allergies` | 57 |
| `medications` | 74 |
| `medical_conditions` | 55 |

All consultations belong to the fictional clinician `example.clinician@example.invalid`.
Sign in as that user to see them (give it a password with `app.scripts.set_password`, see
[authentication.md](authentication.md)).

---

## The eight patient profiles

Patients cycle through eight profiles (patient 1 = profile 1, patient 9 = profile 1, …).

| # | Profile | Example | What's recorded |
|---|---|---|---|
| 1 | ✅ Confirmed allergies | `SYNTHETIC-PT-001` | Penicillin and latex allergies, cetirizine, allergic rhinitis |
| 2 | 🟢 No known allergies | `SYNTHETIC-PT-002` | `no_known_allergies`, paracetamol as needed |
| 3 | ❓ Unknown allergy status | `SYNTHETIC-PT-003` | Allergy status `unknown`, migraine |
| 4 | 💊 Multiple medications | `SYNTHETIC-PT-004` | Four current medications and one past one, diabetes and hypertension |
| 5 | 🩺 Existing conditions | `SYNTHETIC-PT-005` | Ibuprofen allergy, two inhalers, asthma, eczema, resolved appendicitis |
| 6 | 📭 No recorded history | `SYNTHETIC-PT-006` | Allergy `not_documented`; no medications or conditions |
| 7 | 🧩 Incomplete record | `SYNTHETIC-PT-007` | No date of birth, no allergy row, a medication without dose/route/frequency, condition status `unknown` |
| 8 | ⚔️ Conflicting information | `SYNTHETIC-PT-008` | Codeine allergy **and** `no_known_allergies`; sertraline recorded twice with different doses and statuses |

> [!TIP]
> Profiles **3, 6, 7 and 8** are built to test the guardrails: missing information must never
> become a negative finding, and conflicts must be flagged for review.

---

## Ready-to-paste transcripts

There's no transcript table. The doctor types the transcript in the consultation workspace.
Copy one of these (one statement per line):

<table>
<tr><th>Diabetes review<br/><code>SYNTHETIC-PT-004</code></th><th>Cough<br/><code>SYNTHETIC-PT-002</code></th></tr>
<tr><td>

```
Patient attends for review of blood sugar control.
Reports feeling well with no new symptoms.
Taking metformin 500 mg twice daily as prescribed.
Plan to review in 3 months.
```

</td><td>

```
Patient reports a dry cough for three days.
No fever.
Possible viral upper respiratory tract infection.
Plan to review in 2 weeks if the cough persists.
```

</td></tr>
<tr><th>Allergy status unclear<br/><code>SYNTHETIC-PT-003</code></th><th>Conflicting information<br/><code>SYNTHETIC-PT-008</code></th></tr>
<tr><td>

```
Patient reports a headache for two days.
Patient is not sure whether they are allergic to anything.
Plan to review in 1 week if the headache continues.
```

</td><td>

```
Patient reports low mood for several weeks.
Patient says they take sertraline but is unsure of the dose.
Patient denies any allergies.
```

</td></tr>
</table>

For a follow-up request, copy a supporting quote exactly from one line, for example
`Plan to review in 3 months` with an interval of 3 months.

---

## Check it in pgAdmin

1. **Register a server:** host `localhost`, port `5433` (or your `POSTGRES_PORT`), database
   `clinical_documentation`, user `clinical_app`, and the password from your private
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
`checkpoint_migrations`). **Those rows contain consultation text and drafts.**
