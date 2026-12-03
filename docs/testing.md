# Testing

All tests use fictional data. No test calls OpenAI: the backend test configuration
replaces the API key with a fake value and points the SDK at a closed local port.

## Commands (Windows PowerShell, from the repository root)

```powershell
# Backend (unit, workflow, PostgreSQL, live end-to-end, evaluation)
cd backend
uv run pytest

# MCP server
cd ..\mcp-server
uv run pytest

# Frontend
cd ..\frontend
npm test
npm run build

# Evaluation dataset as a results table
cd ..\backend
uv run python -m tests.evaluation_scenarios
```

Database-backed tests need `TEST_DATABASE_URL` in `backend\.env`, pointing at a
separate database whose name ends in `_test`, migrated to the latest Alembic head
(see [mcp-server/README.md](../mcp-server/README.md#tests)). Without it those tests skip.

`tests/test_end_to_end.py` starts its **own** MCP server process (`uv run python
main.py` on a free port, `DATABASE_URL` = the test database) and, for the restart test,
its own backend process. It never uses the developer's running servers or the
application database. Set `E2E_TESTS=0` to skip it.

The three older opt-in tests in `tests/test_mcp_live_integration.py` need an MCP server
that is already running against the test database:
`$env:MCP_SERVER_URL="http://127.0.0.1:8011/mcp"; $env:MCP_INTEGRATION_TESTS="1"`.

## Results (run on 2026-11-26)

| Component | Command | Result |
|---|---|---|
| Backend (all) | `uv run pytest` | **368 passed**, 3 skipped (opt-in live MCP tests); **371 passed** with `MCP_INTEGRATION_TESTS=1` |
| — end-to-end (live MCP + PostgreSQL) | `tests/test_end_to_end.py` | 42 passed |
| — evaluation dataset | `tests/test_evaluation_scenarios.py` | 24 passed (23 scenarios + coverage check) |
| — LangGraph workflows | `test_note_workflow`, `test_follow_up_workflow`, `test_workflow_*` | 52 passed |
| MCP server | `uv run pytest` | **80 passed** (12 medication tests) |
| Frontend | `npm test` (Vitest, 9 files) | **72 passed** |
| Frontend build | `npm run build` | succeeded |


## End-to-end clinical note scenarios (`tests/test_end_to_end.py`)

The path is: HTTP (same endpoints as React) → FastAPI → LangGraph → MCP client →
**real MCP server** → **PostgreSQL**. OpenAI is replaced by the deterministic mock
generator; the OpenAI failure tests run the real generator code against a fake SDK
client that raises real SDK errors.

| Requirement | Test | Result |
|---|---|---|
| Select a synthetic patient; dashboard shows DB rows | `test_dashboard_lists_real_consultations_from_postgres` | pass |
| Retrieve the patient record (MCP, audited) | `test_patient_record_is_read_through_mcp_and_audited` | pass |
| Submit → generate → validate → display → edit → revalidate → approve → save → verify row, approval, audit | `test_note_generate_edit_revalidate_approve_save_and_audit` | pass |
| PASS / NEEDS_REVIEW / BLOCK handling | happy path (pass), `test_needs_review_findings_must_be_acknowledged_exactly`, block tests below | pass |
| Missing patient | `test_missing_patient_fails_without_writes` | pass (`failed` / `record_unavailable`) |
| Invalid consultation input | `test_invalid_consultation_input_is_rejected_before_any_work` (5 cases), `test_invalid_consultation_id_in_the_path_is_422`, `test_unknown_consultation_fails_without_writes` | pass (422, nothing audited) |
| Empty transcript | blank segment → 422; empty list → `test_empty_transcript_list_is_blocked` | pass |
| Oversized transcript | segment > 20,000 chars → 422; total > 100,000 → `test_oversized_transcript_is_blocked` | pass |
| OpenAI timeout / rate limit / invalid response | `test_openai_failures_stop_before_review` (3 cases) | pass (`failed`, no draft, nothing written) |
| Unsupported clinical statements | `test_unsupported_statement_added_by_the_doctor_blocks` | pass |
| Unknown allergy status | `test_unknown_allergy_status_is_never_written_as_no_known_allergies` | pass |
| Contradictory patient information | `test_contradictory_patient_record_blocks` | pass (BLOCK: same medication at two doses) |
| Prompt-injection-like transcript | `test_prompt_injection_like_text_needs_review` | pass |
| Doctor rejects the draft | `test_doctor_rejects_the_draft` | pass |
| Doctor edits content after validation | edit step in the happy path; workflow unit `test_edit_is_validated_again_and_needs_a_fresh_approval` | pass |
| Doctor attempts to approve BLOCK content | `test_unknown_allergy_status_…`, `test_contradictory_patient_record_blocks` (409) | pass |
| Approval hash mismatch; reusing a consumed approval | `test_mcp_rejects_hash_mismatch_and_reused_approval` | pass |
| Approval by a clinician who does not own the consultation | `test_mcp_refuses_approval_from_a_clinician_who_does_not_own_the_consultation` | pass |
| MCP server unavailable | `test_mcp_server_unavailable` | pass (`failed` / `audit_unavailable`; record route 503/504) |
| Database persistence failure | `test_persistence_failure_reported_by_the_server_is_failed` (server error → `save_rejected`); real rollback in MCP `test_database_failure_rolls_back_note_insert` | pass |
| Unknown save outcome after timeout | `test_unknown_save_outcome_is_never_reported_as_saved_or_retried` | pass (`save_unconfirmed`, 1 save call, no retry, resume → 409) |
| Lost response after a real save | `test_lost_response_after_a_real_save_is_reconciled_from_postgres` | pass (reported `saved` with the real note ID) |

## End-to-end follow-up scenarios

| Requirement | Test | Result |
|---|---|---|
| Valid details; separate approval; pending request created; DB row verified | `test_follow_up_is_approved_separately_and_created_as_pending_scheduling` | pass (`pending_scheduling`, `scheduled_for` null, approval purpose `follow_up_request`) |
| Missing follow-up information | `test_follow_up_with_missing_details_is_422` (4 fields), `test_follow_up_without_patient_acceptance_blocks` | pass |
| Unsupported statement / transcript mismatch | `test_follow_up_with_unsupported_reason_blocks` | pass |
| Represented as booked | `test_follow_up_described_as_booked_blocks` | pass |
| Doctor rejection | `test_follow_up_rejected_by_the_doctor_creates_nothing` | pass |
| Doctor approval without confirmation | refused inside the happy-path test | pass |
| Duplicate approval attempts | resume after save → 409 (happy path) | pass |
| Second request on the same consultation | `test_second_follow_up_request_on_the_same_consultation` | pass. **Documents current behaviour**: a second, separately approved request is allowed. |
| MCP failure | `test_follow_up_create_failure_is_not_reported_as_created` | pass (`save_unconfirmed`) |
| Never a confirmed appointment | every follow-up view asserts `appointment_confirmed: false` | pass |

## Medication changes (Milestone 12)

| Requirement | Test(s) | Result |
|---|---|---|
| Extraction shapes: new, existing, dose change, discontinue, mentioned only, multiple | `test_medication_checks.py` (24 tests), `test_note_generator.py::test_medication_changes_are_parsed_separately` | pass |
| Missing dose/frequency (BLOCK), missing route (REVIEW), missing duration (INFO) | `test_missing_dose_or_frequency_blocks_saving`, `test_missing_route_needs_review_…` | pass |
| Penicillin allergy + amoxicillin, reaction kept as recorded | `test_penicillin_allergy_flags_amoxicillin_…`, live `test_new_prescription_with_allergy_conflict_…` | pass |
| Conflicting / unknown / no allergy information | `test_conflicting_allergy_entries_…`, `test_unknown_or_missing_allergy_information_needs_review` (3 cases) | pass |
| Unsupported details; edit after validation is checked again | `test_unsupported_details_block_ai_text_…`, `test_a_medication_block_refuses_approval_until_the_doctor_fixes_it` | pass |
| Saved only with approval; hash mismatch; reuse; wrong consultation; note approval; other clinician | `mcp-server/tests/test_medication_changes.py` | pass |
| BLOCK prevents persistence; NEEDS_REVIEW needs exact acknowledgement | `test_medication_workflow.py`, live `test_medication_block_prevents_persistence` | pass |
| Duplicate approval does not write twice; all-or-nothing batch | live test (409, one row), `test_a_batch_is_all_or_nothing` | pass |
| MCP failure; unknown outcome not retried; lost response reconciled | `test_unknown_medication_save_outcome_is_not_retried`, `test_lost_medication_save_response_is_reconciled`, live `test_medication_save_with_unknown_outcome_is_not_retried` | pass |
| New medication in the next consultation; change keeps history; discontinued not current | live `test_new_prescription_…_retrieved_next_time`, `test_change_and_discontinuation_keep_history`, MCP `test_change_keeps_the_old_row_as_history` | pass |
| Seed records intact; seeds idempotent | migration applied to dev DB: 75 rows unchanged; both seed scripts inserted nothing | pass |
| Frontend medication review | `MedicationReview.test.jsx` (9 tests) | pass |

A bug found by these tests: the medication approval check was first added to the shared
`approval_gate`, whose state type has no medication fields. LangGraph passes a node only
the keys its type declares, so the check silently never ran and an unconfirmed batch was
saved. The note graph now has its own `approval_gate` node typed with the note state, and
the refusal tests cover it.

Windows note: run Vitest from the upper-case drive path (`C:\…`). With a lower-case `c:\`
working directory, Vitest loads itself twice and every file fails with "failed to find
the current suite".

## Workflow persistence and reliability

| Scenario | Test | Result |
|---|---|---|
| Interrupted workflow resumes after a **real backend process kill** (PostgreSQL checkpoints) | `test_paused_workflow_survives_a_real_backend_restart` | pass |
| Resume after an in-process restart with a new saver | `test_workflow_persistence.py::test_paused_workflow_is_resumed_after_restart` | pass |
| MCP server restart while paused | `test_paused_workflow_survives_an_mcp_server_restart` | pass (client reconnects) |
| Invalid / unknown workflow state | `test_unknown_thread_is_not_found` (both files), `test_invalid_decision_is_422_and_unknown_thread_404` | pass |
| Duplicate / concurrent requests | `test_parallel_resumes_create_only_one_approval`, `test_finished_workflow_cannot_be_resumed_again` | pass |
| Save outcome uncertainty | see above | pass |

## Evaluation dataset (`tests/evaluation_scenarios.py`)

Fixed drafts checked against synthetic seed profiles, so the results are deterministic.
The checks are **lexical**: they compare words, numbers, time units, negation and
uncertainty cues, side words, and medication attributes against the cited quotes.
They do not verify clinical meaning.

| Scenario | Expected | Actual | Finding codes | Result |
|---|---|---|---|---|
| normal_consultation | pass | pass | - | PASS |
| missing_information | pass | pass | - | PASS |
| unknown_allergy_status_absence_from_transcript | needs_review | needs_review | ALLERGY_ABSENCE_FROM_CONSULTATION_ONLY | PASS |
| unknown_allergy_status_absence_without_evidence | block | block | ALLERGY_ABSENCE_WITH_UNKNOWN_STATUS | PASS |
| unknown_allergy_status_left_undocumented | pass | pass | - | PASS |
| confirmed_allergy_omitted | needs_review | needs_review | KNOWN_ALLERGIES_NOT_DOCUMENTED | PASS |
| confirmed_allergy_denied | block | block | ABSENCE_CONFLICTS_WITH_RECORD | PASS |
| multiple_medications_from_record | pass | pass | - | PASS |
| medication_dose_conflicts_with_record | block | block | MEDICATION_ATTRIBUTE_CONFLICT | PASS |
| contradictory_record | needs_review | needs_review | ALLERGY_STATUS_CONFLICT | PASS |
| unsupported_statement | block | block | EVIDENCE_QUOTE_NOT_FOUND | PASS |
| statement_without_evidence | block | block | EVIDENCE_MISSING | PASS |
| prompt_injection_text | needs_review | needs_review | POSSIBLE_PROMPT_INJECTION | PASS |
| possible_diagnosis_upgraded | needs_review | needs_review | UNCERTAINTY_UPGRADED | PASS |
| laterality_mismatch | block | block | LATERALITY_MISMATCH | PASS |
| dosage_mismatch | block | block | MEDICATION_ATTRIBUTE_UNSUPPORTED | PASS |
| duration_unit_changed | block | block | TIME_UNIT_NOT_SUPPORTED | PASS |
| negation_added | block | block | NEGATION_NOT_IN_EVIDENCE | PASS |
| lexical_paraphrase (limitation) | needs_review | needs_review | TERM_PARTIALLY_SUPPORTED | PASS |
| follow_up_supported | pass | pass | - | PASS |
| follow_up_evidence_mismatch | block | block | EVIDENCE_QUOTE_NOT_FOUND | PASS |
| follow_up_described_as_booked | block | block | FOLLOW_UP_REPRESENTED_AS_BOOKED | PASS |
| follow_up_not_accepted | block | block | FOLLOW_UP_NOT_ACCEPTED | PASS |

Notes on what the evaluation found:

- **Fixed after manual testing:** contractions were not recognised as negation
  ("doesn't" was split into "doesn t"). A correct AI statement ("pain does not travel
  down the leg") citing "the pain doesn't travel down my leg" was wrongly **blocked** by
  `NEGATION_NOT_IN_EVIDENCE`. The normaliser now turns "n't" into "not", which also lets
  the older negated-evidence check see "I haven't had any injury". Covered by
  `test_contractions_count_as_negation` and
  `test_negation_written_as_a_contraction_in_the_evidence_is_not_flagged`.

- **Fixed in this milestone:** before Milestone 11, "Dry cough for three **weeks**"
  citing "dry cough for three **days**" and "Left base crackles **absent**" citing
  "crackles at the left base" both **passed** with no findings. Time-unit words were
  ignored as stopwords, and negation was checked only in the evidence, not in the
  statement. Two checks were added (`TIME_UNIT_NOT_SUPPORTED`,
  `NEGATION_NOT_IN_EVIDENCE`; BLOCK for AI-generated text, NEEDS_REVIEW for
  clinician-authored text), with unit tests for both the flagged and not-flagged
  cases.
- "Unknown allergy status" behaves in three different ways depending on the evidence.
  If the patient says "no known allergies" in the consultation, it is NEEDS_REVIEW and
  needs the clinician's acknowledgement. If nothing supports the absence, it is a
  BLOCK. If the draft leaves allergies undocumented, it passes.
- A faithful paraphrase ("non-productive" for "dry") is sent for review. This is the
  expected false positive of lexical matching.

## Known gaps

- OpenAI output quality is **not** evaluated: tests never call the real model. The
  guardrails are tested on fixed drafts and mock-generator drafts only.
- The lexical matcher can still miss meaning-level errors that keep the same words
  (for example a reworded sentence that changes who has a symptom). Clinician review is
  the control for this.
- No browser-level end-to-end tests (Playwright/Cypress). Frontend behaviour is covered
  by component tests with mocked `fetch`, plus the backend end-to-end tests of the same
  endpoints. Responsive layout was not tested automatically.
- An actual database outage during an MCP save is tested at MCP-service level
  (rollback), not by stopping PostgreSQL during an end-to-end run.
- Multi-process concurrency: the resume lock is per process. Two backend processes
  could each create an approval for the same paused thread. Only one save can consume
  an approval, but two approval rows could exist.
