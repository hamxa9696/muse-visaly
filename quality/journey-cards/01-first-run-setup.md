# Journey Card: First-run set-up

Status: DRAFT — awaiting product-owner walkthrough approval (Framework v5
Gate D cannot pass on this card until approved; the hash in
quality/journey-cards.json locks this draft so silent drift is detected).

JOURNEY: First-run set-up    TIER: Critical
USER GOAL: Finish set-up on one screen and land on documents, without a terminal.

## Person
A new person, non-technical, on their own Mac or Windows PC.

## Goal
Finish set-up on one screen and land on documents, without a terminal.

## Entry points
- Opening Visaly for the first time (desktop shortcut / `visaly`)
- Set-up row / Gate screen when a check is not done (`web/src/components/Gate.tsx`, `web/src/pages/Setup.tsx`)
- Reopening the app while set-up is unfinished

## Journey
Start from any entry point above and finish at the success observer
below, on the candidate's own computer and Chrome where relevant.

## Steps and states
### Step 1: Open Visaly; system checks run
- idle: Welcome / set-up rows, current step expanded, done rows folded with proof.
- loading: Checking words beside each row (never a wordless spinner); slow API still shows plain checking words.
- empty: No candidate data yet: rows say what is needed, nothing pre-ticked as done.
- partial: Some rows Done with proof, current row expanded, later rows waiting — partial progress is kept and shown.
- error: Plain words naming what failed and the one next step; no raw codes, no [object Object].
- success: Each Done row carries proof from a system check, not a claim.
- recovery: Reopen/refresh resumes at the first not-done row; done proof is re-checked, not assumed.

### Step 2: Candidate does the one 'Needs you' action
- idle: One plain action shown; other rows folded.
- loading: Waiting-on-helper words with a moving indicator after the click.
- empty: Action not yet taken: row stays Needs you, never auto-Done.
- partial: Helper partly ready: row says exactly what is still missing.
- error: Copy does not contradict itself; failure names the fix (bit82 F3).
- success: Row folds to Done only when the system check passes.
- recovery: Retry the same action in place; no restart of set-up, no lost earlier rows.

### Step 3: Finish and go straight to documents
- idle: Last row current; documents not yet shown.
- loading: Final check words, bounded; no frozen timer.
- empty: Nothing to finish: candidate is sent to documents, not an empty dead end.
- partial: All but one row done: only that row blocks, named plainly.
- error: Not-ready stated plainly with the blocking row named; no silent fallback to a browser window.
- success: Candidate lands on documents (card 02) with no intermediate screens.
- recovery: Closing/reopening mid-flow returns to the same row state (UNPROVEN on owner's machine).

## States
Per-step idle / loading / empty / partial / error / success / recovery
are specified under Steps and states above; no step may show a state
outside that table without updating this card (hash change).

## Effects and proof
| Claim | Observer + exact expected reading |
|---|---|
| Done row means the check really passed | System re-check / rendered row proof; test_journey_render fresh journey |
| Slow check still speaks | Rendered checking words; test_bit82_qa_fixes::test_slow_api_loading_state_has_plain_checking_words |
| No false Done / silent fallback | Gate copy + proof_gate no-silent-fallback rule; owner-machine run UNPROVEN |

## Performance budget
First paint + checking words <1 s locally; each check resolves or speaks within 3 s; feedback on click <100 ms (UX contract). Budgets are targets — measured owner-machine timings UNPROVEN.

## Petty Bug Checklist (Appendix B)
Each item maps to an existing test id, or is UNPROVEN. "N/A" is not
used: it needs product-owner approval. A partial mapping proves only
the part named; the rest remains UNPROVEN.

| # | Checklist item | Covered by |
|---|---|---|
| 1 | Double-click or rapid repeated clicks | tests/test_launch_guard.py::test_double_click_and_polling_storm_open_once (partial: app open, not every set-up button) |
| 2 | Empty, huge, Unicode or Japanese input; paths with spaces | UNPROVEN |
| 3 | A slow response (over 3 s) and timeouts | tests/test_bit82_qa_fixes.py::test_slow_api_loading_state_has_plain_checking_words |
| 4 | Offline, or the network drops mid-step | scripts/gate_r.py offline-writer scenario + tests/test_selfupdate.py::test_offline_and_auth_plain_words (partial) |
| 5 | A permission declined, then granted later | UNPROVEN |
| 6 | An older version installed, or an old server still running | tests/test_bit77_single_server.py::test_adopts_newest_and_stops_stale_own (partial: stale server) |
| 7 | A second instance of the app running | tests/test_bit77_single_server.py::test_adopts_newest_and_stops_stale_own (partial) |
| 8 | The app is closed or restarted mid-flow | tests/test_fill_sessions.py::test_session_survives_restart_and_never_keeps_a_password_or_code (partial: session, not every screen) |
| 9 | Partial failure (some parts succeed) | tests/test_journey_render.py::test_fresh_journey_details_continue_and_plain_errors (partial) |
| 10 | Back, refresh, or a reopen after a week | UNPROVEN |
| 11 | Errors shown in human language | tests/test_error_contract.py::test_generic_error_is_plain_and_leaks_nothing (partial: error shape only) |
| 12 | Every control visibly responds, or is visibly disabled | scripts/sentinels.py dead-button class + tests/test_bit83_sentinels_gate_r.py::test_eight_classes_with_controls (partial: L4 screens hooked) |
| 13 | Every timer or counter actually moves | scripts/sentinels.py frozen-timer class + tests/test_bit83_sentinels_gate_r.py::test_eight_classes_with_controls (partial) |
| 14 | Lists have a declared sort order | scripts/sentinels.py sort class + tests/test_bit83_sentinels_gate_r.py::test_eight_classes_with_controls (partial: declared orders only) |
| 15 | No message appears twice | scripts/sentinels.py duplicate class + tests/test_bit83_sentinels_gate_r.py::test_duplicate_is_context_aware (partial) |
| 16 | External actions open the correct target (the user's Chrome, the user's folder) | UNPROVEN |
| 17 | Timezone and date edges | tests/test_adjacent.py::test_dst_shift_is_explicit + tests/test_round2_a.py::test_dst_gap_and_ambiguous_slots_refused (partial: scheduling) |
| 18 | Large data volumes (over 1,000 rows, paging) | UNPROVEN |
| 19 | Upgrade from N-1 and N-2 with real data | tests/test_bit83_sentinels_gate_r.py::test_gate_r_harness_passes_and_names_unproven (scripts/gate_r.py upgrade/rollback L3 rehearsal) (partial: synthetic data; real data UNPROVEN) |
| 20 | Every entry point into the journey works | tests/test_firstrun.py::test_a_new_person_is_walked_through_every_step (partial: one entry path) |

## UX contract overrides
None. Universal UX Contract (Appendix C) applies in full.

## Reference screens
- In repo (bit85, synthetic, hash-locked): quality/reference-screens/01-setup-wide.png, 01-setup-narrow.png, 01-chrome-expanded-wide.png (see MANIFEST.json)
- Generated by tests/test_journey_render.py into $JA_JOURNEY_SHOTS (default /tmp/visaly-journey-shots): 01-welcome.png and numbered step shots
- TO CAPTURE for owner approval: each row state (checking / needs-you / done-with-proof / not-ready) on Mac and Windows

## Success observer
Each Done row shows proof from a system check; the person reaches documents without a terminal.

## Failure in plain words
Every failure names what happened and the one next step. No raw codes,
no [object Object], no false Done, no silent fallback or truncation.

## Never
Never passwords, CAPTCHA/robot-check bypass, or auto-submit. Submit is
always the candidate's own click.

## Evidence tests
tests/test_journey_render.py, tests/test_bit82_qa_fixes.py, tests/test_bit69_onboarding.py, tests/test_firstrun.py

## Approved by / date / hash
APPROVED BY: — (DRAFT, awaiting owner walkthrough)  DATE: —
HASH: see quality/journey-cards.json (sha256 of this file).
