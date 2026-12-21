# Journey Card: Connect writing helper

Status: DRAFT — awaiting product-owner walkthrough approval (Framework v5
Gate D cannot pass on this card until approved; the hash in
quality/journey-cards.json locks this draft so silent drift is detected).

JOURNEY: Connect writing helper    TIER: Critical
USER GOAL: Connect a writing helper (or the local backup) so CV/cover writing can run, without ever giving Visaly a password.

## Person
The candidate signing in to Claude/Codex themselves.

## Goal
Connect a writing helper (or the local backup) so CV/cover writing can run, without ever giving Visaly a password.

## Entry points
- Writer step after documents (card 02)
- Writer picker (`web/src/components/WriterPicker.tsx`) / Settings
- Re-check after installing or signing in to Claude/Codex

## Journey
Start from any entry point above and finish at the success observer
below, on the candidate's own computer and Chrome where relevant.

## Steps and states
### Step 1: Detect installed writers
- idle: Not-installed state with exact install words for this system.
- loading: Checking words while CLIs are probed (cached probe, no hang).
- empty: None installed: plain next step + free local backup offered.
- partial: One writer ready, another not: ready one chosen, other named honestly.
- error: Discovery failure in plain words; GUI PATH (nvm/Volta/desktop app) searched.
- success: Ready writer named; health words match the real CLI state.
- recovery: Install/sign in, then re-check in place; no app restart needed.

### Step 2: Candidate signs in themselves
- idle: Installed-not-signed-in state with the exact sign-in line.
- loading: Waiting words; Visaly never asks for or types a password/token.
- empty: No sign-in yet: stays not-ready, never fake-ready.
- partial: Signed-out choice yields to a ready writer; choice kept when ready/unknown.
- error: Each failure gets its own plain step; work-authorisation text is not misread as an auth error.
- success: Signed-in writer becomes Ready by re-probe proof.
- recovery: Retry sign-in; cancel keeps running state honest until worker stops.

### Step 3: Write (profile / CV / cover) with timer
- idle: Ready state; minimal-token deterministic-first path.
- loading: Timer/counter actually moves; stages reported; slow writer (>3 s) keeps speaking.
- empty: Nothing to write yet: honest empty, no spinning.
- partial: Partial parts saved and reported; fallback writer explicit and visible, never silent.
- error: Timeout/malformed/cancel are plain; no retry storm on same writer.
- success: Written output passes letter checks; elapsed time is monotonic and true.
- recovery: Cancel/retry preserves finished parts; stale heartbeat named plainly.

## States
Per-step idle / loading / empty / partial / error / success / recovery
are specified under Steps and states above; no step may show a state
outside that table without updating this card (hash change).

## Effects and proof
| Claim | Observer + exact expected reading |
|---|---|
| Health words = real CLI state | Writer probe; test_bit70_writer_discovery::test_none_installed, ::test_signed_out_choice_yields_to_ready_writer |
| Timer moves under a slow writer | Rendered timer; test_journey_render::test_profile_timer_advances_with_slow_writer |
| No password ever asked | Copy + flow audit; signed-in quality UNPROVEN (claims ledger) |

## Performance budget
Probe cached, re-check <3 s; writing shows moving timer + stage within 1 s; token use minimal (deterministic first). Real signed-in latency/quality UNPROVEN.

## Petty Bug Checklist (Appendix B)
Each item maps to an existing test id, or is UNPROVEN. "N/A" is not
used: it needs product-owner approval. A partial mapping proves only
the part named; the rest remains UNPROVEN.

| # | Checklist item | Covered by |
|---|---|---|
| 1 | Double-click or rapid repeated clicks | tests/test_launch_guard.py::test_double_click_and_polling_storm_open_once + ActionButton pending guard (partial: not every button) |
| 2 | Empty, huge, Unicode or Japanese input; paths with spaces | UNPROVEN |
| 3 | A slow response (over 3 s) and timeouts | tests/test_bit62_documents.py::test_slow_writer_reports_stages_and_succeeds + tests/test_bit62_documents.py::test_cancel_and_timeout_and_malformed_are_plain |
| 4 | Offline, or the network drops mid-step | scripts/gate_r.py offline-writer scenario + tests/test_selfupdate.py::test_offline_and_auth_plain_words (partial) |
| 5 | A permission declined, then granted later | tests/test_bit70_writer_discovery.py::test_signed_out_choice_yields_to_ready_writer (partial: sign-in declined/absent, then ready) |
| 6 | An older version installed, or an old server still running | tests/test_bit77_single_server.py::test_adopts_newest_and_stops_stale_own (partial: stale server) |
| 7 | A second instance of the app running | tests/test_bit77_single_server.py::test_adopts_newest_and_stops_stale_own (partial: second instance adopts newest) |
| 8 | The app is closed or restarted mid-flow | tests/test_fill_sessions.py::test_session_survives_restart_and_never_keeps_a_password_or_code (partial: session, not every screen) |
| 9 | Partial failure (some parts succeed) | tests/test_bit62_documents.py::test_wrong_source_bad_item_and_synonym_do_not_sink_profile (partial) |
| 10 | Back, refresh, or a reopen after a week | UNPROVEN |
| 11 | Errors shown in human language | tests/test_bit71_writer_errors.py::test_each_failure_gets_its_own_plain_step |
| 12 | Every control visibly responds, or is visibly disabled | scripts/sentinels.py dead-button class + tests/test_bit83_sentinels_gate_r.py::test_eight_classes_with_controls (partial: L4 screens hooked) |
| 13 | Every timer or counter actually moves | tests/test_journey_render.py::test_profile_timer_advances_with_slow_writer + tests/test_bit76_writer_timer_fallback.py::test_elapsed_monotonic_and_heartbeat_age |
| 14 | Lists have a declared sort order | scripts/sentinels.py sort class + tests/test_bit83_sentinels_gate_r.py::test_eight_classes_with_controls (partial: declared orders only) |
| 15 | No message appears twice | scripts/sentinels.py duplicate class + tests/test_bit83_sentinels_gate_r.py::test_duplicate_is_context_aware (partial) |
| 16 | External actions open the correct target (the user's Chrome, the user's folder) | UNPROVEN |
| 17 | Timezone and date edges | tests/test_adjacent.py::test_dst_shift_is_explicit + tests/test_round2_a.py::test_dst_gap_and_ambiguous_slots_refused (partial: scheduling) |
| 18 | Large data volumes (over 1,000 rows, paging) | UNPROVEN |
| 19 | Upgrade from N-1 and N-2 with real data | tests/test_bit83_sentinels_gate_r.py::test_gate_r_harness_passes_and_names_unproven (scripts/gate_r.py upgrade/rollback L3 rehearsal) (partial: synthetic data; real data UNPROVEN) |
| 20 | Every entry point into the journey works | UNPROVEN |

## UX contract overrides
None. Appendix C applies. Override candidate for owner: none proposed.

## Reference screens
- In repo (bit85, synthetic, hash-locked): quality/reference-screens/03-writer-after-documents.png, 03-profile-recovery.png (see MANIFEST.json)
- Generated: tests/test_journey_render.py profile-timer-*.png in $JA_JOURNEY_SHOTS
- TO CAPTURE: not-installed, not-signed-in, ready, failed-plainly states

## Success observer
Writer health words match the real CLI state; no password is ever asked for.

## Failure in plain words
Every failure names what happened and the one next step. No raw codes,
no [object Object], no false Done, no silent fallback or truncation.

## Never
Never passwords, CAPTCHA/robot-check bypass, or auto-submit. Submit is
always the candidate's own click.

## Evidence tests
tests/test_bit70_writer_discovery.py, tests/test_bit71_writer_errors.py, tests/test_bit76_writer_timer_fallback.py

## Approved by / date / hash
APPROVED BY: — (DRAFT, awaiting owner walkthrough)  DATE: —
HASH: see quality/journey-cards.json (sha256 of this file).
