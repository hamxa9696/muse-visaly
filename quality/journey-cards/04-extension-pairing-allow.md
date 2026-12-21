# Journey Card: Add Visaly to Chrome, pair, Allow

Status: DRAFT — awaiting product-owner walkthrough approval (Framework v5
Gate D cannot pass on this card until approved; the hash in
quality/journey-cards.json locks this draft so silent drift is detected).

JOURNEY: Add Visaly to Chrome, pair, Allow    TIER: Critical
USER GOAL: Add Visaly to their own Chrome, pair it with the code from the app, and click Allow themselves.

## Person
The candidate in their own Chrome profile.

## Goal
Add Visaly to their own Chrome, pair it with the code from the app, and click Allow themselves.

## Entry points
- Chrome step in set-up (card 01)
- Extension install guide (`web/src/components/ExtensionInstall.tsx`)
- Extension options page (pairing code / Open Visaly wake)
- Re-pair after update or profile change

## Journey
Start from any entry point above and finish at the success observer
below, on the candidate's own computer and Chrome where relevant.

## Steps and states
### Step 1: Extension folder ready; Load unpacked
- idle: Still picture + ordered Chrome steps (extensions page, Developer mode, Load unpacked, folder).
- loading: Folder-ready check words; read-only proof before instructing.
- empty: No folder yet: guide says so and prepares it first.
- partial: Folder ready but not loaded: step stays current, not Done.
- error: Wrong folder / not loaded: plain correction, no blame words.
- success: Extension present in the candidate's real Chrome profile.
- recovery: Re-run folder preparation; steps resume in order.

### Step 2: Pair with the code from the app
- idle: Code shown in the Visaly app with copy action; guide says plainly where the code is.
- loading: Waiting-for-hello words; app wake (visaly://) offered if app closed.
- empty: Empty code box in extension: never claimed copied/saved.
- partial: Old hello / empty extension distinguished from fresh pairing.
- error: App not answering: wake/port rediscovery, then plain failure with next step.
- success: Code saved with green proof only after extension hello from the real profile.
- recovery: Paste again / reopen app via wake button; auto-watch completes pairing.

### Step 3: Candidate clicks Allow
- idle: Allow-asking state explained before Chrome asks; permissions optional until Allow.
- loading: Waiting words while Chrome prompt is open.
- empty: Allow not yet clicked: pairing still shown honestly as partial.
- partial: Declined/partial: still works within granted scope, limits named.
- error: Declined permission explained plainly; how to grant later shown.
- success: Allow granted by candidate's own click; shipped permissions unchanged before it.
- recovery: Grant later in Chrome; Visaly re-checks and upgrades state without re-pairing (real-profile click UNPROVEN).

## States
Per-step idle / loading / empty / partial / error / success / recovery
are specified under Steps and states above; no step may show a state
outside that table without updating this card (hash change).

## Effects and proof
| Claim | Observer + exact expected reading |
|---|---|
| Pairing proof comes from the real profile | Extension hello; test_extension_journey_render::test_pair_allow_fill_trust (CI Allow substituted — real click UNPROVEN) |
| Code visible before copy is claimed | Rendered code; test_journey_render::test_pairing_code_old_hello_empty_extension_and_copy |
| Closed app can be woken | visaly:// handler; test_bit80_pairing_wake::test_mac_wake_scheme_registered_and_handled + ::test_windows_wake_protocol_registered (owner machines UNPROVEN) |

## Performance budget
Folder/code steps respond <100 ms; hello wait speaks within 1 s and times out plainly; wake attempt bounded. Real Chrome profile timings UNPROVEN.

## Petty Bug Checklist (Appendix B)
Each item maps to an existing test id, or is UNPROVEN. "N/A" is not
used: it needs product-owner approval. A partial mapping proves only
the part named; the rest remains UNPROVEN.

| # | Checklist item | Covered by |
|---|---|---|
| 1 | Double-click or rapid repeated clicks | tests/test_launch_guard.py::test_double_click_and_polling_storm_open_once + ActionButton pending guard (partial: not every button) |
| 2 | Empty, huge, Unicode or Japanese input; paths with spaces | UNPROVEN |
| 3 | A slow response (over 3 s) and timeouts | UNPROVEN |
| 4 | Offline, or the network drops mid-step | scripts/gate_r.py offline-writer scenario + tests/test_selfupdate.py::test_offline_and_auth_plain_words (partial) |
| 5 | A permission declined, then granted later | UNPROVEN (declined-then-granted in real Chrome profile; CI substitutes Allow) |
| 6 | An older version installed, or an old server still running | tests/test_journey_render.py::test_pairing_code_old_hello_empty_extension_and_copy (partial: old hello) |
| 7 | A second instance of the app running | tests/test_bit77_single_server.py::test_adopts_newest_and_stops_stale_own (partial: second instance adopts newest) |
| 8 | The app is closed or restarted mid-flow | tests/test_bit80_pairing_wake.py::test_options_wake_button_and_auto_watch (partial: app closed, wake) |
| 9 | Partial failure (some parts succeed) | UNPROVEN |
| 10 | Back, refresh, or a reopen after a week | UNPROVEN |
| 11 | Errors shown in human language | tests/test_error_contract.py::test_generic_error_is_plain_and_leaks_nothing (partial: error shape only) |
| 12 | Every control visibly responds, or is visibly disabled | scripts/sentinels.py dead-button class + tests/test_bit83_sentinels_gate_r.py::test_eight_classes_with_controls (partial: L4 screens hooked) |
| 13 | Every timer or counter actually moves | scripts/sentinels.py frozen-timer class + tests/test_bit83_sentinels_gate_r.py::test_eight_classes_with_controls (partial) |
| 14 | Lists have a declared sort order | scripts/sentinels.py sort class + tests/test_bit83_sentinels_gate_r.py::test_eight_classes_with_controls (partial: declared orders only) |
| 15 | No message appears twice | scripts/sentinels.py duplicate class + tests/test_bit83_sentinels_gate_r.py::test_duplicate_is_context_aware (partial) |
| 16 | External actions open the correct target (the user's Chrome, the user's folder) | tests/test_extension_journey_render.py::test_pair_allow_fill_trust (partial: test profile, not candidate's own Chrome) |
| 17 | Timezone and date edges | tests/test_adjacent.py::test_dst_shift_is_explicit + tests/test_round2_a.py::test_dst_gap_and_ambiguous_slots_refused (partial: scheduling) |
| 18 | Large data volumes (over 1,000 rows, paging) | UNPROVEN |
| 19 | Upgrade from N-1 and N-2 with real data | tests/test_bit83_sentinels_gate_r.py::test_gate_r_harness_passes_and_names_unproven (scripts/gate_r.py upgrade/rollback L3 rehearsal) (partial: synthetic data; real data UNPROVEN) |
| 20 | Every entry point into the journey works | tests/test_bit80_pairing_wake.py::test_not_found_offers_open_app_action (partial) |

## UX contract overrides
None. Appendix C applies; rule 10 (user's real target) is the point of this card.

## Reference screens
- Generated by tests/test_extension_journey_render.py in $JA_JOURNEY_SHOTS: 01-welcome.png, 02-guide.png, 03-code-copy.png, 04-paired.png, 05-allow-asking.png, 06-allow-done.png
- Generated by tests/test_journey_render.py: 08-old-hello-code-visible.png, 09-fresh-paired-code-visible.png, 10-extension-empty-code.png, 11-extension-code-saved.png
- TO CAPTURE: real-profile Allow prompt + declined state (owner machine)

## Success observer
Extension says hello from the real profile; shipped permissions stay optional until Allow.

## Failure in plain words
Every failure names what happened and the one next step. No raw codes,
no [object Object], no false Done, no silent fallback or truncation.

## Never
Never passwords, CAPTCHA/robot-check bypass, or auto-submit. Submit is
always the candidate's own click.

## Evidence tests
tests/test_extension_journey_render.py, tests/test_bit80_pairing_wake.py, tests/test_bit69_onboarding.py

## Approved by / date / hash
APPROVED BY: — (DRAFT, awaiting owner walkthrough)  DATE: —
HASH: see quality/journey-cards.json (sha256 of this file).
