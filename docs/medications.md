# Medication changes

> **This is a clinical documentation assistant, not an e-prescribing system.** Approving
> medication changes records them in the patient's medication list in this application's
> database. Nothing is signed, issued, or sent to a pharmacy, and the app never claims
> that a prescription was issued electronically.

## What is extracted

The note workflow's single OpenAI call returns the note draft **and** a separate list of
`medication_changes` (schema `MedicationChange` in `backend/app/schemas/clinical_note.py`).
The prompt (`backend/app/prompts/clinical_note_prompt.txt`, rule 9) defines four actions:

| Action | Meaning | Written to the database? |
|---|---|---|
| `new` | The clinician explicitly prescribes or starts a medication today | Yes: a new `current` row |
| `change` | The clinician changes the dose or frequency of a recorded medication | Yes: old row → `historical`, new `current` row that references it |
| `discontinue` | The clinician stops a recorded medication | Yes: row → `historical` |
| `existing` | A recorded medication confirmed as still taken | No |

A medication that was only **discussed or mentioned** is not a change and should be left
out. If the model includes it anyway, the action-wording check below blocks it.
Fields: name, strength, dose, route, frequency, duration, explicit start/end date, and
`record_source_id` (for change/discontinue/existing). Missing values stay `null`; nothing
is filled in. The source consultation, the patient, and the prescribing clinician come
from the workflow's trusted context and the approval, never from the model.

The changes are stored separately from the note. The note text, its rendering and its
content hash are unchanged, so existing note approvals work exactly as before.

## Checks (`backend/app/guardrails/medication_checks.py`)

The medication checks run in `validate_note`, on the generated list and again after every
edit, and produce their **own report**. A BLOCK there refuses approval until the doctor
edits or removes the item. It does not end the note workflow.

| Check | Code | AI-extracted | Edited by the clinician |
|---|---|---|---|
| Citation must exist verbatim | `EVIDENCE_QUOTE_NOT_FOUND`, `EVIDENCE_SOURCE_NOT_FOUND` | BLOCK | BLOCK |
| No citation | `EVIDENCE_MISSING` / `CLINICIAN_STATEMENT_UNSOURCED` | BLOCK | INFO |
| Change/discontinue/existing must match a record medication | `MEDICATION_NOT_IN_RECORD` | BLOCK | BLOCK |
| Quote must show the action ("start", "increase", "stop"…) | `MEDICATION_ACTION_NOT_SUPPORTED` | BLOCK | REVIEW |
| Name must appear in the quote (new) | `MEDICATION_NOT_IN_SOURCES` | BLOCK | REVIEW |
| Every stated strength/dose/route/frequency/duration must be in the quote or record | `MEDICATION_ATTRIBUTE_UNSUPPORTED` | BLOCK | REVIEW |
| New/change without a dose or strength, or without a frequency | `MEDICATION_DETAILS_INCOMPLETE` | BLOCK | BLOCK |
| No route stated | `MEDICATION_ROUTE_NOT_STATED` | REVIEW | REVIEW |
| No duration stated | `MEDICATION_DURATION_NOT_STATED` | INFO | INFO |
| Start or end date given | `MEDICATION_DATE_UNVERIFIED` | REVIEW | REVIEW |
| New medication already current in the record | `MEDICATION_ALREADY_CURRENT` | REVIEW | REVIEW |
| Possible conflict with a recorded allergy | `MEDICATION_ALLERGY_CONFLICT` | REVIEW | REVIEW |
| Allergy status unknown, empty, not documented, or conflicting | `MEDICATION_ALLERGY_STATUS_UNKNOWN` | REVIEW | REVIEW |
| Interactions not checked | `MEDICATION_INTERACTIONS_NOT_CHECKED` | INFO | INFO |

### Allergy behaviour

- Each new or changed medication is compared with every recorded allergy, **by name**
  ("Ibuprofen" vs "Ibuprofen") and **by a small, fixed drug-class table** (`DRUG_CLASSES`:
  penicillins, NSAIDs, opioids). Example: penicillin allergy + amoxicillin → possible
  conflict, same class "penicillins".
- A possible conflict is **NEEDS_REVIEW**: the doctor must tick that specific finding
  before anything is saved. It is not a BLOCK, because the clinician may knowingly decide to
  prescribe (for example, a recorded intolerance rather than an allergy). The reaction and
  severity are shown **exactly as recorded** (`medication_conflicts` in the workflow view),
  with a note that the recorded reaction alone does not show an immune-mediated allergy.
- Unknown, empty, "not documented", or conflicting allergy records give
  `MEDICATION_ALLERGY_STATUS_UNKNOWN`: the check could not be completed.
- **The class table is not a drug database.** No match never means "safe". Allergy
  records are never created, changed, or removed by this feature.

### Drug interactions: not implemented

The project has no reliable, verified interaction data source, and the LLM is not used
as one. `check_interactions()` is the boundary where a verified service can be connected
later. Until then, every new or changed medication gets the INFO finding
`MEDICATION_INTERACTIONS_NOT_CHECKED`, which the review screen shows.

## Review in the frontend

The **Medication review** section (`frontend/src/components/MedicationReview.jsx`) sits
between the note and the approval panel, separate from the note editor. It shows:
- the current medications from the record;
- each extracted item with an action badge, every detail ("Not stated" when missing),
  the cited quote, any allergy conflict with the recorded reaction, and its findings.

The doctor can **Edit** an item (it becomes clinician-authored and is checked again) or
**Reject** it (after a confirmation it is removed; this is audited as
`workflow.medication_rejected`). Each item needs its own confirmation ("I confirm this new
prescription"), and each NEEDS_REVIEW finding needs a tick. The single **Approve and save**
button stays disabled until the note review and the medication review are both complete.
A blocked item has no confirmation box.

## Approval and persistence (MCP)

```
approve (review_confirmed + note acks, medications_confirmed + medication acks)
  → approval_gate (note)   then the same gate for the medication report
  → approve_note → save_note                          (unchanged)
  → approve_medications → MCP approve_medication_changes
        approver = consultation clinician? consultation open? batch valid?
        store sha256(canonical batch), purpose "medication_changes"
  → save_medications    → MCP save_medication_changes
        same patient and consultation? hash equal? approval unused?
        change/discontinue target still active and same name?
        one transaction: insert/end rows + consume approval + audit
```

- Medications are written only **after** the note is confirmed saved. If the note save
  fails, no medication call is made.
- One approval covers one exact batch. Reusing it, changing any field, or using a note or
  follow-up approval is rejected. A batch is all-or-nothing.
- An uncertain medication save is **never retried**. The workflow reads
  `approvals.consumed_at`: consumed → saved; otherwise `medication_status:
  save_unconfirmed`, and the workflow cannot be resumed into a second save.
- The view reports `medication_status` separately from the note status
  (`saved` / `failed` / `save_unconfirmed`). The screen says "Medication changes saved" only
  when the MCP server confirmed it.

## Database (migration `c3a91f5e2b7d`)

New nullable columns on `medications`, so the 75 seeded rows are unchanged:

| Column | Meaning |
|---|---|
| `strength`, `duration` | Extra prescription details |
| `consultation_id` → consultations | Consultation that created this row |
| `prescribed_by_user_id` → users | The approving clinician |
| `approval_id` → approvals | The single-use approval that authorised the row |
| `replaces_medication_id` → medications | For a change: the earlier row, kept as `historical` |
| `ended_in_consultation_id` → consultations | Consultation in which this row was changed or stopped |

The approval check constraints now allow `purpose = 'medication_changes'`, with no note
version and no single target row. Consumption is recorded by `consumed_at`, in the same
transaction as the medication writes.

## The next consultation

`get_patient_record` returns `current` and `unknown` rows as `current_medications`, now
with each row's `id`, strength, duration and source consultation, plus a new
`medication_history` list of `historical` rows. After a save:
- a new prescription appears in `current_medications` of every later read;
- a changed medication shows the new row as current and the old row in history;
- a discontinued medication is no longer current and appears in history.

The next note workflow therefore drafts from the updated list. This is verified end to end
by `test_new_prescription_with_allergy_conflict_is_reviewed_saved_and_retrieved_next_time`
and `test_change_and_discontinuation_keep_history`.

## Privacy

Audit events carry codes, IDs and counts only (`new_count`, `change_count`,
`discontinue_count`), never medication names. Traces record the change count and finding
codes only.

## Limitations

- Lexical matching only. The model may still mis-classify an action, which the action-wording
  check and the clinician's review are there to catch.
- The allergy class table is small and illustrative. There is no interaction checking.
- No dose-range, renal or hepatic checks, no formulary, and no e-prescribing.
- Two separately approved workflows can add the same new medication twice. The second one
  gets `MEDICATION_ALREADY_CURRENT` (NEEDS_REVIEW) once the first is saved.
- The medication approval rides on the same doctor action as the note approval. It is a
  separate MCP approval, but not a separate button.
