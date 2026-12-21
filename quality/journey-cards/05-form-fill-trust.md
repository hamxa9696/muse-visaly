# Journey Card: Fill a form, trust check, candidate submits

Status: DRAFT — awaiting product-owner walkthrough approval (Framework v5
Gate D cannot pass on this card until approved; the hash in
quality/journey-cards.json locks this draft so silent drift is detected).

JOURNEY: Fill a form, trust check, candidate submits    TIER: Critical
USER GOAL: Have the form filled in their real Chrome, answer parked questions inline, pass a trust check, and press Submit themselves.

## Person
The candidate reviewing a filled employer form.

## Goal
Have the form filled in their real Chrome, answer parked questions inline, pass a trust check, and press Submit themselves.

## Entry points
- Apply / prepare action on a job (card 06)
- Application detail / run page (`web/src/pages/ApplicationDetail.tsx`, `Run.tsx`)
- Reopening a parked application to answer questions

## Journey
Start from any entry point above and finish at the success observer
below, on the candidate's own computer and Chrome where relevant.

## Steps and states
### Step 1: Fill the form in real Chrome
- idle: Form opens in candidate's Chrome; fill plan/counts shown.
- loading: Filling step x of y with moving progress; slow portal named, not frozen.
- empty: No fillable fields: plain empty result, nothing claimed filled.
- partial: Deterministic answers filled; AI/parked questions held back and counted.
- error: Sign-in page / robot check: stop plainly, candidate signs in; never bypass.
- success: Filled values read back from real controls; fields total/filled/parked + documents attached reported.
- recovery: Resume fill after sign-in/interruption without overwriting candidate edits.

### Step 2: Answer parked questions inline
- idle: Parked questions shown where they appear, with the form's own options.
- loading: Saving an answer shows pending then proof in place.
- empty: No parked questions: section absent/honest, not an error stack.
- partial: Some answered, some parked: counts update, duplicates shown once.
- error: Invalid answer refused plainly in place; other answers kept.
- success: Answer written to the real control and read back.
- recovery: Leave and return: answers persist; stale state never overwrites newer edits.

### Step 3: Trust check; candidate submits
- idle: Trust state idle until check runs; declarations unticked.
- loading: Checking words; blockers/warnings separated.
- empty: No application / unknown id: refused plainly, never ready (bit82 F1).
- partial: Warnings only: candidate decides, warnings stay visible.
- error: Blockers named with fixes; empty record/session never reads ready.
- success: Ready only for a real application passing checks; candidate presses Submit themselves.
- recovery: Fix blockers and re-check; Visaly never submits, even on retry/refresh.

## States
Per-step idle / loading / empty / partial / error / success / recovery
are specified under Steps and states above; no step may show a state
outside that table without updating this card (hash change).

## Effects and proof
| Claim | Observer + exact expected reading |
|---|---|
| Filled = read back from controls | Bench/zoo fixture observers; tests/test_bench.py, tests/test_zoo.py (live employer forms UNPROVEN, Bits 11/12) |
| Unknown application never ready | test_bit82_qa_fixes::test_unknown_application_is_refused_plainly_not_ready + ::test_empty_record_and_session_never_reads_ready |
| Visaly never submits | Fixture submit-watchers in bench/zoo; declarations unticked |

## Performance budget
Fill progress speaks within 1 s, step x of y throughout; trust check <3 s locally or speaks. Live-portal timings UNPROVEN.

## Petty Bug Checklist (Appendix B)
Each item maps to an existing test id, or is UNPROVEN. "N/A" is not
used: it needs product-owner approval. A partial mapping proves only
the part named; the rest remains UNPROVEN.

| # | Checklist item | Covered by |
|---|---|---|
| 1 | Double-click or rapid repeated clicks | UNPROVEN |
| 2 | Empty, huge, Unicode or Japanese input; paths with spaces | UNPROVEN |
| 3 | A slow response (over 3 s) and timeouts | tests/test_status.py::test_filling_step_x_of_y_and_slow_portal |
| 4 | Offline, or the network drops mid-step | UNPROVEN |
| 5 | A permission declined, then granted later | UNPROVEN |
| 6 | An older version installed, or an old server still running | UNPROVEN |
| 7 | A second instance of the app running | UNPROVEN |
| 8 | The app is closed or restarted mid-flow | UNPROVEN |
| 9 | Partial failure (some parts succeed) | tests/test_bit68_inline_route.py::test_duplicate_parked_labels_show_once (partial: partial/parked presentation) |
| 10 | Back, refresh, or a reopen after a week | UNPROVEN |
| 11 | Errors shown in human language | tests/test_error_contract.py::test_generic_error_is_plain_and_leaks_nothing (partial: error shape only) |
| 12 | Every control visibly responds, or is visibly disabled | UNPROVEN |
| 13 | Every timer or counter actually moves | tests/test_status.py::test_filling_step_x_of_y_and_slow_portal (partial: progress, not a timer) |
| 14 | Lists have a declared sort order | UNPROVEN |
| 15 | No message appears twice | tests/test_bit68_inline_route.py::test_duplicate_parked_labels_show_once |
| 16 | External actions open the correct target (the user's Chrome, the user's folder) | UNPROVEN (candidate's own Chrome on a live employer form — Bits 11/12) |
| 17 | Timezone and date edges | UNPROVEN |
| 18 | Large data volumes (over 1,000 rows, paging) | UNPROVEN |
| 19 | Upgrade from N-1 and N-2 with real data | UNPROVEN |
| 20 | Every entry point into the journey works | UNPROVEN |

## UX contract overrides
None. Appendix C applies. Hard rules restated below (Never) are not overridable.

## Reference screens
- Existing (outside repo): ~/workspace/visaly-v2/complex-form-shots/01-step1-before.png, 02-step1-filled.png, 03-final.png (fixture, not a live employer form)
- TO CAPTURE: parked inline questions, trust blockers vs warnings, ready state — then five live forms (Bits 11/12)

## Success observer
Filled values read back from real controls; declarations unticked; Visaly never submits.

## Failure in plain words
Every failure names what happened and the one next step. No raw codes,
no [object Object], no false Done, no silent fallback or truncation.

## Never
Never passwords, CAPTCHA/robot-check bypass, or auto-submit. Submit is
always the candidate's own click.

## Evidence tests
tests/test_bench.py, tests/test_zoo.py, tests/test_bit82_qa_fixes.py, tests/test_bit68_inline_route.py

## Approved by / date / hash
APPROVED BY: — (DRAFT, awaiting owner walkthrough)  DATE: —
HASH: see quality/journey-cards.json (sha256 of this file).
