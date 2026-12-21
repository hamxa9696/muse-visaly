# Journey Card: Add CV and documents

Status: DRAFT — awaiting product-owner walkthrough approval (Framework v5
Gate D cannot pass on this card until approved; the hash in
quality/journey-cards.json locks this draft so silent drift is detected).

JOURNEY: Add CV and documents    TIER: Critical
USER GOAL: Add CV/documents and see each one sorted by kind, with any warning shown plainly.

## Person
The candidate with real files, some hostile or oversized.

## Goal
Add CV/documents and see each one sorted by kind, with any warning shown plainly.

## Entry points
- Straight after set-up (card 01)
- Documents page (`web/src/pages/Documents.tsx`)
- Re-adding / replacing a document from the documents list

## Journey
Start from any entry point above and finish at the success observer
below, on the candidate's own computer and Chrome where relevant.

## Steps and states
### Step 1: Add files (picker or folder)
- idle: Empty state invites adding CV/documents; nothing claimed sorted.
- loading: Reading words per file; list updates as each file finishes.
- empty: No documents: honest empty state with the add action, no fake rows.
- partial: Some files sorted, others still reading or refused — each row says its own state.
- error: Unreadable/hostile file refused plainly; other files unaffected.
- success: Row shows kind + confidence from content, not filename alone.
- recovery: Re-add the refused file after fixing it; already-sorted files stay.

### Step 2: Sorting and duplicate handling
- idle: Sorted list idle, primary CV marked.
- loading: Re-sort shows working words; primary choice not silently changed.
- empty: Single document: no duplicate UI noise.
- partial: Duplicate (same) flagged; primary kept, override offered.
- error: Wrong-kind risk shown as low confidence, never silently trusted.
- success: Content outranks name/slot; duplicates identified, nothing overwritten.
- recovery: Candidate overrides kind/primary; choice survives reopen (partially tested).

### Step 3: Oversized / cut documents
- idle: Normal document shows no cut warning.
- loading: Long read shows progress words, not a frozen screen.
- empty: — (empty covered in step 1).
- partial: Cut at reading limit: warning on that row, rest of list intact.
- error: Cut is never silent (bit82 F2); warning says what was cut.
- success: Warning visible wherever the document is used downstream.
- recovery: Replace with a shorter/full file; warning clears only on re-read proof.

## States
Per-step idle / loading / empty / partial / error / success / recovery
are specified under Steps and states above; no step may show a state
outside that table without updating this card (hash change).

## Effects and proof
| Claim | Observer + exact expected reading |
|---|---|
| Kind comes from content | Classifier observer; test_bit62_documents::test_content_outranks_name_and_slot |
| Oversized cut is announced | Row warning; test_bit82_qa_fixes::test_oversized_document_warns_it_was_cut + ::test_normal_document_has_no_cut_warning |
| Nothing silently overwritten | Duplicate handling; test_bit62_documents::test_multiple_cvs_primary_duplicate_and_override |

## Performance budget
Small files sorted <3 s each locally with reading words immediately; large files show progress within 1 s. Owner-machine timings UNPROVEN.

## Petty Bug Checklist (Appendix B)
Each item maps to an existing test id, or is UNPROVEN. "N/A" is not
used: it needs product-owner approval. A partial mapping proves only
the part named; the rest remains UNPROVEN.

| # | Checklist item | Covered by |
|---|---|---|
| 1 | Double-click or rapid repeated clicks | tests/test_launch_guard.py::test_double_click_and_polling_storm_open_once + ActionButton pending guard (partial: not every button) |
| 2 | Empty, huge, Unicode or Japanese input; paths with spaces | tests/test_bit82_qa_fixes.py::test_oversized_document_warns_it_was_cut + tests/test_bit86_round6.py::test_unicode_name_in_folder_with_spaces_sorts (partial: huge/Unicode/paths-with-spaces proven bit86; Japanese UNPROVEN — excluded for now) |
| 3 | A slow response (over 3 s) and timeouts | UNPROVEN |
| 4 | Offline, or the network drops mid-step | scripts/gate_r.py offline-writer scenario + tests/test_selfupdate.py::test_offline_and_auth_plain_words (partial) |
| 5 | A permission declined, then granted later | UNPROVEN |
| 6 | An older version installed, or an old server still running | tests/test_bit77_single_server.py::test_adopts_newest_and_stops_stale_own (partial: stale server) |
| 7 | A second instance of the app running | tests/test_bit77_single_server.py::test_adopts_newest_and_stops_stale_own (partial: second instance adopts newest) |
| 8 | The app is closed or restarted mid-flow | tests/test_fill_sessions.py::test_session_survives_restart_and_never_keeps_a_password_or_code (partial: session, not every screen) |
| 9 | Partial failure (some parts succeed) | tests/test_bit62_documents.py::test_wrong_source_bad_item_and_synonym_do_not_sink_profile (partial) |
| 10 | Back, refresh, or a reopen after a week | UNPROVEN |
| 11 | Errors shown in human language | tests/test_error_contract.py::test_generic_error_is_plain_and_leaks_nothing (partial: error shape only) |
| 12 | Every control visibly responds, or is visibly disabled | scripts/sentinels.py dead-button class + tests/test_bit83_sentinels_gate_r.py::test_eight_classes_with_controls (partial: L4 screens hooked) |
| 13 | Every timer or counter actually moves | scripts/sentinels.py frozen-timer class + tests/test_bit83_sentinels_gate_r.py::test_eight_classes_with_controls (partial) |
| 14 | Lists have a declared sort order | tests/test_bit62_documents.py::test_compile_payload_orders_primary_cv_first_and_maps_kinds (partial: payload order; on-screen list sort UNPROVEN) |
| 15 | No message appears twice | tests/test_bit62_documents.py::test_multiple_cvs_primary_duplicate_and_override (partial: duplicate documents, not duplicate messages) |
| 16 | External actions open the correct target (the user's Chrome, the user's folder) | UNPROVEN |
| 17 | Timezone and date edges | tests/test_adjacent.py::test_dst_shift_is_explicit + tests/test_round2_a.py::test_dst_gap_and_ambiguous_slots_refused (partial: scheduling) |
| 18 | Large data volumes (over 1,000 rows, paging) | UNPROVEN |
| 19 | Upgrade from N-1 and N-2 with real data | tests/test_bit83_sentinels_gate_r.py::test_gate_r_harness_passes_and_names_unproven (scripts/gate_r.py upgrade/rollback L3 rehearsal) (partial: synthetic data; real data UNPROVEN) |
| 20 | Every entry point into the journey works | UNPROVEN |

## UX contract overrides
None. Appendix C applies; Japanese/RTL input is explicitly out of scope for now (owner decision) — checklist item 2 stays partly UNPROVEN, not N/A.

## Reference screens
- In repo (bit85, synthetic, hash-locked): quality/reference-screens/02-documents-mixed-sorted.png (see MANIFEST.json)
- TO CAPTURE: empty state, reading state, duplicate row, cut-warning row

## Success observer
Documents list shows kind and any warning; nothing is silently truncated or overwritten.

## Failure in plain words
Every failure names what happened and the one next step. No raw codes,
no [object Object], no false Done, no silent fallback or truncation.

## Never
Never passwords, CAPTCHA/robot-check bypass, or auto-submit. Submit is
always the candidate's own click.

## Evidence tests
tests/test_bit62_documents.py, tests/test_bit82_qa_fixes.py

## Approved by / date / hash
APPROVED BY: — (DRAFT, awaiting owner walkthrough)  DATE: —
HASH: see quality/journey-cards.json (sha256 of this file).
