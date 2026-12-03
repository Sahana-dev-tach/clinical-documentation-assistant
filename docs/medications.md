# 💊 Medication changes

[← Back to README](../README.md) · [All docs](README.md)

> [!IMPORTANT]
> **This is a documentation assistant, not an e-prescribing system.** Approving medication
> changes updates the patient's medication list in this app's database. Nothing is signed,
> issued or sent to a pharmacy, and the app never claims a prescription was issued.

**In short:** the AI spots medication changes in the transcript, safety checks look at each
one, the clinician confirms them one by one, and the MCP server saves them with their own
single-use approval, **only after the note itself is saved**.

```mermaid
flowchart LR
    T[Transcript] --> X["AI extracts<br/>changes"] --> C["Checks:<br/>evidence · details · allergies"]
    C --> R{{"Clinician reviews<br/>each item"}}
    R -->|edit| C
    R -->|confirm all| N[Note saved] --> A[MCP approval] --> S[(Medication list<br/>updated)]
```

---

## 1. What is extracted

The note workflow's single OpenAI call returns the note draft **and** a separate list of
`medication_changes` (schema `MedicationChange` in `backend/app/schemas/clinical_note.py`,
rules in `backend/app/prompts/clinical_note_prompt.txt`, rule 9).

| Action | Meaning | What's written to the database |
|---|---|---|
| 🆕 `new` | The clinician starts a medication today | A new `current` row |
| 🔄 `change` | The clinician changes the dose or frequency of a recorded medication | Old row → `historical`, plus a new `current` row that points to it |
| ⏹️ `discontinue` | The clinician stops a recorded medication | Row → `historical` |
| ✔️ `existing` | A recorded medication confirmed as still taken | Nothing |

- A medication that's only **mentioned or discussed** isn't a change. If the model includes
  one anyway, the action-wording check blocks it.
- **Fields:** name, strength, dose, route, frequency, duration, start and end date, and
  `record_source_id` (for change / discontinue / existing). Missing values stay `null`;
  nothing is filled in.
- **From trusted context, never from the model:** the consultation, the patient and the
  prescribing clinician.
- Changes are stored **separately from the note**. The note text and its hash are unchanged,
  so note approvals work exactly as before.

---

## 2. The checks

Code: `backend/app/guardrails/medication_checks.py`. The checks run in `validate_note`, on the
first draft and after every edit, and produce their **own report**. A BLOCK refuses approval
until the doctor edits or removes the item, but it doesn't end the note workflow.

The same problem can be treated differently depending on who wrote it:

| Check | Code | AI wrote it | Clinician edited it |
|---|---|---|---|
| Quote must exist word for word | `EVIDENCE_QUOTE_NOT_FOUND`, `EVIDENCE_SOURCE_NOT_FOUND` | ⛔ BLOCK | ⛔ BLOCK |
| No citation | `EVIDENCE_MISSING` / `CLINICIAN_STATEMENT_UNSOURCED` | ⛔ BLOCK | ℹ️ INFO |
| Change / stop / existing must match a recorded medication | `MEDICATION_NOT_IN_RECORD` | ⛔ BLOCK | ⛔ BLOCK |
| Quote must show the action ("start", "increase", "stop"…) | `MEDICATION_ACTION_NOT_SUPPORTED` | ⛔ BLOCK | ⚠️ REVIEW |
| Name must appear in the quote (new) | `MEDICATION_NOT_IN_SOURCES` | ⛔ BLOCK | ⚠️ REVIEW |
| Every stated detail must be in the quote or the record | `MEDICATION_ATTRIBUTE_UNSUPPORTED` | ⛔ BLOCK | ⚠️ REVIEW |
| New / change without a dose or strength, or without a frequency | `MEDICATION_DETAILS_INCOMPLETE` | ⛔ BLOCK | ⛔ BLOCK |
| No route stated | `MEDICATION_ROUTE_NOT_STATED` | ⚠️ REVIEW | ⚠️ REVIEW |
| No duration stated | `MEDICATION_DURATION_NOT_STATED` | ℹ️ INFO | ℹ️ INFO |
| A start or end date is given | `MEDICATION_DATE_UNVERIFIED` | ⚠️ REVIEW | ⚠️ REVIEW |
| A new medication is already current | `MEDICATION_ALREADY_CURRENT` | ⚠️ REVIEW | ⚠️ REVIEW |
| Possible conflict with a recorded allergy | `MEDICATION_ALLERGY_CONFLICT` | ⚠️ REVIEW | ⚠️ REVIEW |
| Allergy status unknown, empty, not documented or conflicting | `MEDICATION_ALLERGY_STATUS_UNKNOWN` | ⚠️ REVIEW | ⚠️ REVIEW |
| Interactions not checked | `MEDICATION_INTERACTIONS_NOT_CHECKED` | ℹ️ INFO | ℹ️ INFO |

### ⚠️ Allergy checks

- Each new or changed medication is compared with every recorded allergy, **by name**
  ("Ibuprofen" vs "Ibuprofen") and **by a small fixed drug-class table** (`DRUG_CLASSES`:
  penicillins, NSAIDs, opioids). *Example: a penicillin allergy plus amoxicillin is a possible
  conflict in the "penicillins" class.*
- A possible conflict is **NEEDS_REVIEW, not BLOCK**. The doctor must tick that specific
  finding before anything is saved, because they may decide to prescribe knowingly (for
  example, when the record shows an intolerance rather than an allergy).
- The reaction and severity are shown **exactly as recorded** (`medication_conflicts`), with a
  note that the recorded reaction alone doesn't prove an immune-mediated allergy.
- Unknown, empty, "not documented" or conflicting allergy records give
  `MEDICATION_ALLERGY_STATUS_UNKNOWN`: the check couldn't be completed.

> [!WARNING]
> **The class table is not a drug database.** No match never means "safe". This feature
> never creates, changes or removes allergy records.

### 🚫 Drug interactions: not built

There's no reliable, verified interaction data source, and the AI is **not** used as one.
`check_interactions()` is where a verified service could be connected later. Until then,
every new or changed medication gets the INFO finding `MEDICATION_INTERACTIONS_NOT_CHECKED`,
which the review screen shows.

---

## 3. Review in the browser

The **Medication review** section (`frontend/src/components/MedicationReview.jsx`) sits
between the note and the approval panel, separate from the note editor. It shows:

- the current medications from the record
- each extracted item with an action badge, every detail ("Not stated" when missing), the
  cited quote, any allergy conflict with the recorded reaction, and its findings

The doctor can:
- **Edit** an item. It becomes clinician-written and is checked again.
- **Reject** an item. After a confirmation it's removed, and this is audited as
  `workflow.medication_rejected`.
- **Confirm** each item individually ("I confirm this new prescription") and tick every
  NEEDS_REVIEW finding. A blocked item has no confirmation box.

The single **Approve and save** button stays disabled until **both** the note review and the
medication review are complete.

---

## 4. Approval and saving (MCP)

```mermaid
sequenceDiagram
    participant BE as Backend
    participant MCP as MCP server
    participant DB as PostgreSQL
    Note over BE: approve = note confirmation + acks,<br/>medications_confirmed + medication acks
    BE->>BE: approval gate (note), then (medications)
    BE->>MCP: approve_note → save_note (unchanged)
    BE->>MCP: approve_medication_changes
    MCP->>MCP: approver = clinician? visit open? batch valid?
    MCP->>DB: store sha256(batch), purpose "medication_changes"
    BE->>MCP: save_medication_changes
    MCP->>MCP: same patient and visit? hash equal? approval unused?<br/>target still active with the same name?
    MCP->>DB: insert / end rows + use up approval + audit (one transaction)
```

- Medications are written **only after the note is confirmed saved**. If the note save fails,
  no medication call is made.
- **One approval covers one exact batch.** Reusing it, changing any field, or using a note or
  follow-up approval is rejected. A batch saves completely or not at all.
- **An uncertain save is never retried.** The workflow checks `approvals.consumed_at`: if
  it's used, the batch counts as saved; otherwise `medication_status: save_unconfirmed`, and the
  workflow can't be resumed into a second save.
- The view reports `medication_status` (`saved` / `failed` / `save_unconfirmed`) separately
  from the note. The screen says "Medication changes saved" only when MCP confirmed it.

---

## 5. Database changes (migration `c3a91f5e2b7d`)

New, optional columns on `medications`, so the 75 seeded rows are unchanged:

| Column | Meaning |
|---|---|
| `strength`, `duration` | Extra prescription details |
| `consultation_id` → consultations | The consultation that created this row |
| `prescribed_by_user_id` → users | The approving clinician |
| `approval_id` → approvals | The single-use approval that authorised it |
| `replaces_medication_id` → medications | For a change: the earlier row, kept as `historical` |
| `ended_in_consultation_id` → consultations | The consultation in which it was changed or stopped |

Approval constraints now allow `purpose = 'medication_changes'`, with no note version and no
single target row. Use is recorded by `consumed_at`, in the same transaction as the writes.

---

## 6. The next consultation

`get_patient_record` returns `current` and `unknown` rows as `current_medications` (with each
row's `id`, strength, duration and source consultation), plus a `medication_history` list of
`historical` rows. After a save:

| You saved… | Next time the record shows… |
|---|---|
| A new prescription | It in `current_medications` |
| A change | The new row as current, the old row in history |
| A discontinuation | It no longer current, and in history |

So the next note is drafted from the updated list. Verified end to end by
`test_new_prescription_with_allergy_conflict_is_reviewed_saved_and_retrieved_next_time` and
`test_change_and_discontinuation_keep_history`.

## 7. Privacy

Audit events carry codes, IDs and counts only (`new_count`, `change_count`,
`discontinue_count`), never medication names. Traces record the change count and finding
codes only.

## 8. Limitations

- **Word matching only.** The model may still misclassify an action. The action-wording
  check and the clinician's review are there to catch it.
- **Small, illustrative allergy table** and **no interaction checking**.
- **No** dose-range, kidney or liver checks, no formulary, and no e-prescribing.
- Two separately approved workflows can add the same new medication twice. The second gets
  `MEDICATION_ALREADY_CURRENT` (NEEDS_REVIEW) once the first is saved.
- The medication approval comes from the same doctor action as the note approval: a separate
  MCP approval, but not a separate button.
