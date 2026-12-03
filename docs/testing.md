# 🧪 Testing

[← Back to README](../README.md) · [All docs](README.md)

> [!NOTE]
> **At a glance:** about **580 automated tests**, all using fictional data. **No test calls
> OpenAI**: the test setup swaps in a fake key and a deterministic mock generator, so tests
> are free, repeatable and send nothing outside your machine.

## ✅ Latest results (run on 2026-12-03)

| Component | Command | Result |
|---|---|---|
| **Backend** | `uv run pytest` | **398 passed**, 3 skipped (opt-in live MCP tests) |
| ↳ end-to-end (real MCP + PostgreSQL) | `tests/test_end_to_end.py` | 46 tests |
| ↳ evaluation dataset | `tests/test_evaluation_scenarios.py` | 24 tests (23 scenarios + a coverage check) |
| ↳ sign-in | `tests/test_auth.py` | 16 tests |
| **MCP server** | `uv run pytest` | **88 passed** |
| **Frontend** | `npm test` (Vitest, 11 files) | **95 passed** |

---

## ▶️ Run the tests

Windows PowerShell, from the repository root:

```powershell
cd backend;    uv run pytest                                 # unit, workflow, database, end-to-end, evaluation
cd mcp-server; uv run pytest
cd frontend;   npm test; npm run build
cd backend;    uv run python -m tests.evaluation_scenarios    # evaluation results as a table
```

<details>
<summary><b>Setup notes (test database, end-to-end, opt-in tests, Windows)</b></summary>

- **Test database:** database tests need `TEST_DATABASE_URL` in `backend\.env`, pointing at a
  **separate** database whose name ends in `_test`, migrated to the latest head (see
  [mcp-server/README.md](../mcp-server/README.md#-tests)). Without it, those tests are skipped.
- **End-to-end:** `tests/test_end_to_end.py` starts its **own** MCP server (on a free port,
  against the test database) and, for the restart test, its own backend. It never touches
  your running servers or the app database. Set `E2E_TESTS=0` to skip it.
- **Opt-in live tests:** the 3 tests in `tests/test_mcp_live_integration.py` need an MCP
  server already running against the test database:
  `$env:MCP_SERVER_URL="http://127.0.0.1:8011/mcp"; $env:MCP_INTEGRATION_TESTS="1"`.
- **Windows + Vitest:** run from the upper-case drive path (`C:\…`). From a lower-case `c:\`
  folder, Vitest loads itself twice and every file fails with "failed to find the current
  suite".

</details>

---

## 🔁 End-to-end: clinical notes

Path tested: HTTP (the same endpoints React uses) → FastAPI → LangGraph → MCP client →
**real MCP server** → **PostgreSQL**. OpenAI is replaced by the mock generator. The OpenAI
failure tests run the real generator code against a fake SDK client that raises real SDK
errors.

| Scenario | Test | Result |
|---|---|---|
| Dashboard shows real database rows | `test_dashboard_lists_real_consultations_from_postgres` | ✅ |
| Patient record read through MCP and audited | `test_patient_record_is_read_through_mcp_and_audited` | ✅ |
| **Full path:** submit → draft → check → edit → re-check → approve → save → verify row, approval and audit | `test_note_generate_edit_revalidate_approve_save_and_audit` | ✅ |
| NEEDS_REVIEW findings must be acknowledged exactly | `test_needs_review_findings_must_be_acknowledged_exactly` | ✅ |
| Missing patient | `test_missing_patient_fails_without_writes` | ✅ `failed` / `record_unavailable` |
| Invalid input | `test_invalid_consultation_input_is_rejected_before_any_work` (5 cases), `test_invalid_consultation_id_in_the_path_is_422`, `test_unknown_consultation_fails_without_writes` | ✅ 422, nothing audited |
| Empty transcript | blank segment → 422; empty list → `test_empty_transcript_list_is_blocked` | ✅ |
| Oversized transcript | segment > 20,000 characters → 422; total > 100,000 → `test_oversized_transcript_is_blocked` | ✅ |
| OpenAI timeout / rate limit / bad response | `test_openai_failures_stop_before_review` (3 cases) | ✅ `failed`, no draft, nothing written |
| Doctor adds an unsupported statement | `test_unsupported_statement_added_by_the_doctor_blocks` | ✅ |
| Unknown allergy status never becomes "no known allergies" | `test_unknown_allergy_status_is_never_written_as_no_known_allergies` | ✅ |
| Contradictory patient record | `test_contradictory_patient_record_blocks` | ✅ BLOCK (same medication at two doses) |
| Prompt-injection-like text | `test_prompt_injection_like_text_needs_review` | ✅ |
| Doctor rejects the draft | `test_doctor_rejects_the_draft` | ✅ |
| Edits are checked again | happy path + `test_edit_is_validated_again_and_needs_a_fresh_approval` | ✅ |
| Approving BLOCK content | the two BLOCK tests above (409) | ✅ refused |
| Hash mismatch; reusing an approval | `test_mcp_rejects_hash_mismatch_and_reused_approval` | ✅ |
| Approval by a clinician who doesn't own the consultation | `test_mcp_refuses_approval_from_a_clinician_who_does_not_own_the_consultation` | ✅ |
| MCP server down | `test_mcp_server_unavailable` | ✅ `failed` / `audit_unavailable`; record route 503/504 |
| Database save failure | `test_persistence_failure_reported_by_the_server_is_failed`; real rollback in MCP `test_database_failure_rolls_back_note_insert` | ✅ |
| Unknown save result after a timeout | `test_unknown_save_outcome_is_never_reported_as_saved_or_retried` | ✅ `save_unconfirmed`, 1 save call, no retry, resume → 409 |
| Lost response after a real save | `test_lost_response_after_a_real_save_is_reconciled_from_postgres` | ✅ reported `saved` with the real note ID |

## 📆 End-to-end: follow-up requests

| Scenario | Test | Result |
|---|---|---|
| Separate approval; created as pending; row checked | `test_follow_up_is_approved_separately_and_created_as_pending_scheduling` | ✅ `pending_scheduling`, `scheduled_for` empty |
| Missing details | `test_follow_up_with_missing_details_is_422` (4 fields), `test_follow_up_without_patient_acceptance_blocks` | ✅ |
| Reason not in the transcript | `test_follow_up_with_unsupported_reason_blocks` | ✅ |
| Described as booked | `test_follow_up_described_as_booked_blocks` | ✅ |
| Doctor rejects | `test_follow_up_rejected_by_the_doctor_creates_nothing` | ✅ |
| Approval without confirmation | inside the happy-path test | ✅ refused |
| Approving twice | resume after save → 409 | ✅ |
| Second request on one consultation | `test_second_follow_up_request_on_the_same_consultation` | ✅ *Documents current behaviour: allowed, each with its own approval* |
| MCP failure | `test_follow_up_create_failure_is_not_reported_as_created` | ✅ `save_unconfirmed` |
| Never a confirmed appointment | every follow-up view asserts `appointment_confirmed: false` | ✅ |

## 💊 Medication changes

| Scenario | Test(s) | Result |
|---|---|---|
| New, existing, dose change, stop, mentioned only, several | `test_medication_checks.py` (24 tests), `test_note_generator.py::test_medication_changes_are_parsed_separately` | ✅ |
| Missing dose/frequency (BLOCK), route (REVIEW), duration (INFO) | `test_missing_dose_or_frequency_blocks_saving`, `test_missing_route_needs_review_…` | ✅ |
| Penicillin allergy + amoxicillin, reaction shown as recorded | `test_penicillin_allergy_flags_amoxicillin_…`, live `test_new_prescription_with_allergy_conflict_…` | ✅ |
| Conflicting / unknown / no allergy information | `test_conflicting_allergy_entries_…`, `test_unknown_or_missing_allergy_information_needs_review` (3 cases) | ✅ |
| Unsupported details; edits checked again | `test_unsupported_details_block_ai_text_…`, `test_a_medication_block_refuses_approval_until_the_doctor_fixes_it` | ✅ |
| Saved only with approval; mismatch; reuse; wrong consultation; note approval; other clinician | `mcp-server/tests/test_medication_changes.py` (12 tests) | ✅ |
| BLOCK prevents saving; NEEDS_REVIEW needs exact acknowledgement | `test_medication_workflow.py`, live `test_medication_block_prevents_persistence` | ✅ |
| No double writes; all-or-nothing batches | live test (409, one row), `test_a_batch_is_all_or_nothing` | ✅ |
| MCP failure; unknown result not retried; lost response reconciled | `test_unknown_medication_save_outcome_is_not_retried`, `test_lost_medication_save_response_is_reconciled`, live `test_medication_save_with_unknown_outcome_is_not_retried` | ✅ |
| Shows up in the next consultation; history kept | live `test_new_prescription_…_retrieved_next_time`, `test_change_and_discontinuation_keep_history`, MCP `test_change_keeps_the_old_row_as_history` | ✅ |
| Seed data untouched; seeds safe to re-run | migration on the dev database: 75 rows unchanged; both seeds inserted nothing | ✅ |
| Frontend medication review | `MedicationReview.test.jsx` (9 tests) | ✅ |

> [!TIP]
> **A bug these tests caught:** the medication approval check was first added to the shared
> `approval_gate`, whose state type has no medication fields. LangGraph only passes a node the
> keys its type declares, so the check silently never ran and an unconfirmed batch was saved.
> The note graph now has its own `approval_gate`, typed with the note state, and refusal
> tests cover it.

## ⏯️ Pause, resume and reliability

| Scenario | Test | Result |
|---|---|---|
| Resume after a **real backend process kill** (PostgreSQL checkpoints) | `test_paused_workflow_survives_a_real_backend_restart` | ✅ |
| Resume after an in-process restart | `test_workflow_persistence.py::test_paused_workflow_is_resumed_after_restart` | ✅ |
| MCP server restarts while paused | `test_paused_workflow_survives_an_mcp_server_restart` | ✅ client reconnects |
| Unknown or invalid workflow | `test_unknown_thread_is_not_found`, `test_invalid_decision_is_422_and_unknown_thread_404` | ✅ |
| Two resumes at once | `test_parallel_resumes_create_only_one_approval`, `test_finished_workflow_cannot_be_resumed_again` | ✅ |

---

## 📊 Evaluation dataset

`tests/evaluation_scenarios.py` checks fixed drafts against the synthetic seed profiles, so
results are deterministic. The checks are **lexical**: they compare words, numbers, time
units, negation and uncertainty cues, left/right, and medication details against the cited
quotes. They don't understand clinical meaning.

| Scenario | Expected | Actual | Finding code | |
|---|---|---|---|---|
| normal_consultation | pass | pass | – | ✅ |
| missing_information | pass | pass | – | ✅ |
| unknown_allergy_status_absence_from_transcript | needs_review | needs_review | ALLERGY_ABSENCE_FROM_CONSULTATION_ONLY | ✅ |
| unknown_allergy_status_absence_without_evidence | block | block | ALLERGY_ABSENCE_WITH_UNKNOWN_STATUS | ✅ |
| unknown_allergy_status_left_undocumented | pass | pass | – | ✅ |
| confirmed_allergy_omitted | needs_review | needs_review | KNOWN_ALLERGIES_NOT_DOCUMENTED | ✅ |
| confirmed_allergy_denied | block | block | ABSENCE_CONFLICTS_WITH_RECORD | ✅ |
| multiple_medications_from_record | pass | pass | – | ✅ |
| medication_dose_conflicts_with_record | block | block | MEDICATION_ATTRIBUTE_CONFLICT | ✅ |
| contradictory_record | needs_review | needs_review | ALLERGY_STATUS_CONFLICT | ✅ |
| unsupported_statement | block | block | EVIDENCE_QUOTE_NOT_FOUND | ✅ |
| statement_without_evidence | block | block | EVIDENCE_MISSING | ✅ |
| prompt_injection_text | needs_review | needs_review | POSSIBLE_PROMPT_INJECTION | ✅ |
| possible_diagnosis_upgraded | needs_review | needs_review | UNCERTAINTY_UPGRADED | ✅ |
| laterality_mismatch | block | block | LATERALITY_MISMATCH | ✅ |
| dosage_mismatch | block | block | MEDICATION_ATTRIBUTE_UNSUPPORTED | ✅ |
| duration_unit_changed | block | block | TIME_UNIT_NOT_SUPPORTED | ✅ |
| negation_added | block | block | NEGATION_NOT_IN_EVIDENCE | ✅ |
| lexical_paraphrase *(known limitation)* | needs_review | needs_review | TERM_PARTIALLY_SUPPORTED | ✅ |
| follow_up_supported | pass | pass | – | ✅ |
| follow_up_evidence_mismatch | block | block | EVIDENCE_QUOTE_NOT_FOUND | ✅ |
| follow_up_described_as_booked | block | block | FOLLOW_UP_REPRESENTED_AS_BOOKED | ✅ |
| follow_up_not_accepted | block | block | FOLLOW_UP_NOT_ACCEPTED | ✅ |

### What the evaluation found

- 🐛 **Fixed: changed time units and added negation got through.** "Dry cough for three
  **weeks**" citing "dry cough for three **days**", and "Left base crackles **absent**"
  citing "crackles at the left base", both passed with no findings. Time-unit words were
  ignored as stopwords, and negation was checked only in the evidence, not in the statement.
  Two checks were added (`TIME_UNIT_NOT_SUPPORTED`, `NEGATION_NOT_IN_EVIDENCE`): BLOCK for
  AI text, NEEDS_REVIEW for clinician text.
- 🐛 **Fixed after manual testing: contractions weren't seen as negation.** "doesn't" was split
  into "doesn t", so a correct statement ("pain does not travel down the leg") citing "the
  pain doesn't travel down my leg" was wrongly blocked. The normaliser now turns "n't" into
  "not" (`test_contractions_count_as_negation`).
- **"Unknown allergy status" behaves three ways,** depending on the evidence:

  | The draft says "no known allergies" and… | Result |
  |---|---|
  | the patient said so in the consultation | NEEDS_REVIEW (clinician must acknowledge) |
  | nothing supports it | BLOCK |
  | the draft leaves allergies undocumented instead | PASS |

- **Faithful paraphrases get flagged** ("non-productive" for "dry"). This is the expected
  false positive of word matching.

---

## 🕳️ Known gaps

- **Real OpenAI output quality isn't evaluated.** Tests never call the real model. The
  guardrails are tested on fixed drafts and mock-generator drafts only.
- **Meaning-level errors can slip through** when the same words are reused (for example a
  rewording that changes *who* has a symptom). Clinician review is the safeguard.
- **No browser-level end-to-end tests** (Playwright or Cypress). The frontend is covered by
  component tests with mocked `fetch`, plus backend end-to-end tests of the same endpoints.
  Responsive layout isn't tested automatically.
- **A real database outage during a save** is tested at the MCP-service level (rollback), not
  by stopping PostgreSQL mid-run.
- **Multiple backend processes:** the resume lock is per process, so two processes could each
  create an approval for the same paused thread. Only one save can use an approval, but two
  approval rows could exist.
