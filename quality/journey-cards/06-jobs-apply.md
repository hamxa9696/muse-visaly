# Journey Card: Find jobs and prepare applications

Status: DRAFT — awaiting product-owner walkthrough approval (Framework v5
Gate D cannot pass on this card until approved; the hash in
quality/journey-cards.json locks this draft so silent drift is detected).

JOURNEY: Find jobs and prepare applications    TIER: Standard
USER GOAL: Choose roles, countries and a salary floor, see matching jobs newest-first, and prepare applications to review.

## Person
The candidate choosing roles/countries and salary floor.

## Goal
Choose roles, countries and a salary floor, see matching jobs newest-first, and prepare applications to review.

## Entry points
- Jobs page (`web/src/pages/Jobs.tsx`)
- Strategy/goals (`web/src/pages/Strategy.tsx`) feeding the search
- Daily/wider search run from Today/Activity

## Journey
Start from any entry point above and finish at the success observer
below, on the candidate's own computer and Chrome where relevant.

## Steps and states
### Step 1: Set roles, countries, salary floor
- idle: Current choices shown; salary floor as typed.
- loading: Saving shows pending then proof; no silent keep of old value.
- empty: No choices yet: honest empty with first action.
- partial: Some choices saved, one refused: refused one named, rest kept.
- error: Invalid salary refused plainly (bit82 F2); one bad currency rejects the whole salary.
- success: Saved salary is the salary typed, read back from storage.
- recovery: Correct the value in place; unknown ids refuse plainly, never crash.

### Step 2: Find jobs
- idle: Search idle with last-run state honest.
- loading: Searching words; postings appear as read; slow boards named.
- empty: No jobs yet: honest empty, not a spinner forever.
- partial: Some boards read, failing board skipped and reported; rest still shown.
- error: Board refusal stops that board plainly; dropped page retried once then skipped.
- success: Jobs newest-first within tier; goal countries covered; shipped boards searched.
- recovery: Re-run/refresh keeps found jobs; restart resumes search at most twice, sending never auto-resumes.

### Step 3: Prepare applications
- idle: Job list idle with prepare action per job.
- loading: Preparing words with counts; queue state true (never 'queued' after vanishing).
- empty: Nothing prepared: honest empty queue.
- partial: Some prepared, some needs-you: each application filed where it stands.
- error: Preparation failure plain per application; others unaffected.
- success: Prepared application ready for card 05 review; sent only by candidate.
- recovery: Cancel unknown task is not ok (bit82 F2); cancel real task honestly, retry preserves prepared work.

## States
Per-step idle / loading / empty / partial / error / success / recovery
are specified under Steps and states above; no step may show a state
outside that table without updating this card (hash change).

## Effects and proof
| Claim | Observer + exact expected reading |
|---|---|
| Salary saved = salary typed | Storage read-back; test_bit82_qa_fixes::test_invalid_salary_floors_are_plain_errors_not_silent_keeps |
| Newest-first within tier | Ordered list observer; test_find_jobs::test_then_the_newest_postings_with_the_candidates_titles_flagged_or_not |
| Partial board failure keeps the rest | test_find_jobs::test_a_request_still_failing_is_skipped_and_the_rest_is_read |

## Performance budget
Choices save <1 s or speak; postings stream as read, first results before full search ends; list sort declared. Live-board timings UNPROVEN.

## Petty Bug Checklist (Appendix B)
Each item maps to an existing test id, or is UNPROVEN. "N/A" is not
used: it needs product-owner approval. A partial mapping proves only
the part named; the rest remains UNPROVEN.

| # | Checklist item | Covered by |
|---|---|---|
| 1 | Double-click or rapid repeated clicks | tests/test_launch_guard.py::test_double_click_and_polling_storm_open_once + ActionButton pending guard (partial: not every button) |
| 2 | Empty, huge, Unicode or Japanese input; paths with spaces | tests/test_bit82_qa_fixes.py::test_invalid_salary_floors_are_plain_errors_not_silent_keeps (partial: invalid input; huge/Unicode UNPROVEN) |
| 3 | A slow response (over 3 s) and timeouts | UNPROVEN |
| 4 | Offline, or the network drops mid-step | tests/test_find_jobs.py::test_a_dropped_page_is_tried_again_then_skipped_without_losing_the_rest (partial: board drop, not candidate offline) |
| 5 | A permission declined, then granted later | UNPROVEN |
| 6 | An older version installed, or an old server still running | tests/test_bit77_single_server.py::test_adopts_newest_and_stops_stale_own (partial: stale server) |
| 7 | A second instance of the app running | tests/test_bit77_single_server.py::test_adopts_newest_and_stops_stale_own (partial: second instance adopts newest) |
| 8 | The app is closed or restarted mid-flow | tests/test_fresh_start.py::test_finding_jobs_starts_again_after_a_restart_twice_at_most_and_sending_never (partial) |
| 9 | Partial failure (some parts succeed) | tests/test_find_jobs.py::test_a_request_still_failing_is_skipped_and_the_rest_is_read |
| 10 | Back, refresh, or a reopen after a week | UNPROVEN |
| 11 | Errors shown in human language | tests/test_error_contract.py::test_generic_error_is_plain_and_leaks_nothing (partial: error shape only) |
| 12 | Every control visibly responds, or is visibly disabled | scripts/sentinels.py dead-button class + tests/test_bit83_sentinels_gate_r.py::test_eight_classes_with_controls (partial: L4 screens hooked) |
| 13 | Every timer or counter actually moves | scripts/sentinels.py frozen-timer class + tests/test_bit83_sentinels_gate_r.py::test_eight_classes_with_controls (partial) |
| 14 | Lists have a declared sort order | tests/test_find_jobs.py::test_then_the_newest_postings_with_the_candidates_titles_flagged_or_not |
| 15 | No message appears twice | scripts/sentinels.py duplicate class + tests/test_bit83_sentinels_gate_r.py::test_duplicate_is_context_aware (partial) |
| 16 | External actions open the correct target (the user's Chrome, the user's folder) | UNPROVEN |
| 17 | Timezone and date edges | tests/test_adjacent.py::test_dst_shift_is_explicit + tests/test_round2_a.py::test_dst_gap_and_ambiguous_slots_refused (partial: scheduling) |
| 18 | Large data volumes (over 1,000 rows, paging) | UNPROVEN |
| 19 | Upgrade from N-1 and N-2 with real data | tests/test_bit83_sentinels_gate_r.py::test_gate_r_harness_passes_and_names_unproven (scripts/gate_r.py upgrade/rollback L3 rehearsal) (partial: synthetic data; real data UNPROVEN) |
| 20 | Every entry point into the journey works | UNPROVEN |

## UX contract overrides
None. Appendix C applies (newest-first sort is rule 7).

## Reference screens
- Generated by tests/test_journey_render.py numbered shots in $JA_JOURNEY_SHOTS (jobs steps within fresh journey)
- TO CAPTURE: honest empty jobs, salary-error state, preparing/needs-you states

## Success observer
Salary saved is the salary typed, or a plain error; unknown ids refuse plainly.

## Failure in plain words
Every failure names what happened and the one next step. No raw codes,
no [object Object], no false Done, no silent fallback or truncation.

## Never
Never passwords, CAPTCHA/robot-check bypass, or auto-submit. Submit is
always the candidate's own click.

## Evidence tests
tests/test_journey_render.py, tests/test_bit82_qa_fixes.py, tests/test_find_jobs.py

## Approved by / date / hash
APPROVED BY: — (DRAFT, awaiting owner walkthrough)  DATE: —
HASH: see quality/journey-cards.json (sha256 of this file).
