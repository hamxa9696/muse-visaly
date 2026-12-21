# Owner walkthrough — Journey Cards (bit83, DRAFT)

Status: DRAFT awaiting product-owner approval. Nothing here is approved yet;
Framework v5 Gate D cannot pass on any card until you walk it through and
approve it (or change it). Approving a card means: these are the right steps,
the right words for every state, and the right proof — on your Mac/Windows
and your Chrome where the card says so. It does not mean the product already
does all of this; UNPROVEN items stay UNPROVEN until tested at their level.

How to use: for each card, read the goal and each step's states, look at the
reference screens named in the card (existing shots are outside the repo in
~/workspace/visaly-v2/*-shots or generated into $JA_JOURNEY_SHOTS; TO CAPTURE
items need fresh screenshots), then tick Approve or write the change you want.
Any change re-hashes the card in quality/journey-cards.json — deliberate,
never silent. Checklist items marked UNPROVEN in a card are known gaps, not
claims; "N/A" on any checklist item needs your explicit approval.

## First-run set-up (`01-first-run-setup`, tier Critical)

Goal: Finish set-up on one screen and land on documents, without a terminal.

Card: quality/journey-cards/01-first-run-setup.md · sha256 3a78be90298b… · Petty Bug Checklist UNPROVEN: 13/20 (rest mapped to existing tests, some partial — see card).

### Step: Open Visaly; system checks run
- idle: Welcome / set-up rows, current step expanded, done rows folded with proof.
- loading: Checking words beside each row (never a wordless spinner); slow API still shows plain checking words.
- empty: No candidate data yet: rows say what is needed, nothing pre-ticked as done.
- partial: Some rows Done with proof, current row expanded, later rows waiting — partial progress is kept and shown.
- error: Plain words naming what failed and the one next step; no raw codes, no [object Object].
- success: Each Done row carries proof from a system check, not a claim.
- recovery: Reopen/refresh resumes at the first not-done row; done proof is re-checked, not assumed.

### Step: Candidate does the one 'Needs you' action
- idle: One plain action shown; other rows folded.
- loading: Waiting-on-helper words with a moving indicator after the click.
- empty: Action not yet taken: row stays Needs you, never auto-Done.
- partial: Helper partly ready: row says exactly what is still missing.
- error: Copy does not contradict itself; failure names the fix (bit82 F3).
- success: Row folds to Done only when the system check passes.
- recovery: Retry the same action in place; no restart of set-up, no lost earlier rows.

### Step: Finish and go straight to documents
- idle: Last row current; documents not yet shown.
- loading: Final check words, bounded; no frozen timer.
- empty: Nothing to finish: candidate is sent to documents, not an empty dead end.
- partial: All but one row done: only that row blocks, named plainly.
- error: Not-ready stated plainly with the blocking row named; no silent fallback to a browser window.
- success: Candidate lands on documents (card 02) with no intermediate screens.
- recovery: Closing/reopening mid-flow returns to the same row state (UNPROVEN on owner's machine).

Owner decision: [ ] Approve as written   [ ] Approve with changes below   [ ] Not yet
Changes / words you want instead: ______________________________________

## Add CV and documents (`02-documents`, tier Critical)

Goal: Add CV/documents and see each one sorted by kind, with any warning shown plainly.

Card: quality/journey-cards/02-documents.md · sha256 7955b1f30bc2… · Petty Bug Checklist UNPROVEN: 15/20 (rest mapped to existing tests, some partial — see card).

### Step: Add files (picker or folder)
- idle: Empty state invites adding CV/documents; nothing claimed sorted.
- loading: Reading words per file; list updates as each file finishes.
- empty: No documents: honest empty state with the add action, no fake rows.
- partial: Some files sorted, others still reading or refused — each row says its own state.
- error: Unreadable/hostile file refused plainly; other files unaffected.
- success: Row shows kind + confidence from content, not filename alone.
- recovery: Re-add the refused file after fixing it; already-sorted files stay.

### Step: Sorting and duplicate handling
- idle: Sorted list idle, primary CV marked.
- loading: Re-sort shows working words; primary choice not silently changed.
- empty: Single document: no duplicate UI noise.
- partial: Duplicate (same) flagged; primary kept, override offered.
- error: Wrong-kind risk shown as low confidence, never silently trusted.
- success: Content outranks name/slot; duplicates identified, nothing overwritten.
- recovery: Candidate overrides kind/primary; choice survives reopen (partially tested).

### Step: Oversized / cut documents
- idle: Normal document shows no cut warning.
- loading: Long read shows progress words, not a frozen screen.
- empty: — (empty covered in step 1).
- partial: Cut at reading limit: warning on that row, rest of list intact.
- error: Cut is never silent (bit82 F2); warning says what was cut.
- success: Warning visible wherever the document is used downstream.
- recovery: Replace with a shorter/full file; warning clears only on re-read proof.

Owner decision: [ ] Approve as written   [ ] Approve with changes below   [ ] Not yet
Changes / words you want instead: ______________________________________

## Connect writing helper (`03-writer`, tier Critical)

Goal: Connect a writing helper (or the local backup) so CV/cover writing can run, without ever giving Visaly a password.

Card: quality/journey-cards/03-writer.md · sha256 dbc0637dc27b… · Petty Bug Checklist UNPROVEN: 15/20 (rest mapped to existing tests, some partial — see card).

### Step: Detect installed writers
- idle: Not-installed state with exact install words for this system.
- loading: Checking words while CLIs are probed (cached probe, no hang).
- empty: None installed: plain next step + free local backup offered.
- partial: One writer ready, another not: ready one chosen, other named honestly.
- error: Discovery failure in plain words; GUI PATH (nvm/Volta/desktop app) searched.
- success: Ready writer named; health words match the real CLI state.
- recovery: Install/sign in, then re-check in place; no app restart needed.

### Step: Candidate signs in themselves
- idle: Installed-not-signed-in state with the exact sign-in line.
- loading: Waiting words; Visaly never asks for or types a password/token.
- empty: No sign-in yet: stays not-ready, never fake-ready.
- partial: Signed-out choice yields to a ready writer; choice kept when ready/unknown.
- error: Each failure gets its own plain step; work-authorisation text is not misread as an auth error.
- success: Signed-in writer becomes Ready by re-probe proof.
- recovery: Retry sign-in; cancel keeps running state honest until worker stops.

### Step: Write (profile / CV / cover) with timer
- idle: Ready state; minimal-token deterministic-first path.
- loading: Timer/counter actually moves; stages reported; slow writer (>3 s) keeps speaking.
- empty: Nothing to write yet: honest empty, no spinning.
- partial: Partial parts saved and reported; fallback writer explicit and visible, never silent.
- error: Timeout/malformed/cancel are plain; no retry storm on same writer.
- success: Written output passes letter checks; elapsed time is monotonic and true.
- recovery: Cancel/retry preserves finished parts; stale heartbeat named plainly.

Owner decision: [ ] Approve as written   [ ] Approve with changes below   [ ] Not yet
Changes / words you want instead: ______________________________________

## Add Visaly to Chrome, pair, Allow (`04-extension-pairing-allow`, tier Critical)

Goal: Add Visaly to their own Chrome, pair it with the code from the app, and click Allow themselves.

Card: quality/journey-cards/04-extension-pairing-allow.md · sha256 319d7175eb37… · Petty Bug Checklist UNPROVEN: 15/20 (rest mapped to existing tests, some partial — see card).

### Step: Extension folder ready; Load unpacked
- idle: Still picture + ordered Chrome steps (extensions page, Developer mode, Load unpacked, folder).
- loading: Folder-ready check words; read-only proof before instructing.
- empty: No folder yet: guide says so and prepares it first.
- partial: Folder ready but not loaded: step stays current, not Done.
- error: Wrong folder / not loaded: plain correction, no blame words.
- success: Extension present in the candidate's real Chrome profile.
- recovery: Re-run folder preparation; steps resume in order.

### Step: Pair with the code from the app
- idle: Code shown in the Visaly app with copy action; guide says plainly where the code is.
- loading: Waiting-for-hello words; app wake (visaly://) offered if app closed.
- empty: Empty code box in extension: never claimed copied/saved.
- partial: Old hello / empty extension distinguished from fresh pairing.
- error: App not answering: wake/port rediscovery, then plain failure with next step.
- success: Code saved with green proof only after extension hello from the real profile.
- recovery: Paste again / reopen app via wake button; auto-watch completes pairing.

### Step: Candidate clicks Allow
- idle: Allow-asking state explained before Chrome asks; permissions optional until Allow.
- loading: Waiting words while Chrome prompt is open.
- empty: Allow not yet clicked: pairing still shown honestly as partial.
- partial: Declined/partial: still works within granted scope, limits named.
- error: Declined permission explained plainly; how to grant later shown.
- success: Allow granted by candidate's own click; shipped permissions unchanged before it.
- recovery: Grant later in Chrome; Visaly re-checks and upgrades state without re-pairing (real-profile click UNPROVEN).

Owner decision: [ ] Approve as written   [ ] Approve with changes below   [ ] Not yet
Changes / words you want instead: ______________________________________

## Fill a form, trust check, candidate submits (`05-form-fill-trust`, tier Critical)

Goal: Have the form filled in their real Chrome, answer parked questions inline, pass a trust check, and press Submit themselves.

Card: quality/journey-cards/05-form-fill-trust.md · sha256 2eecd75910d9… · Petty Bug Checklist UNPROVEN: 15/20 (rest mapped to existing tests, some partial — see card).

### Step: Fill the form in real Chrome
- idle: Form opens in candidate's Chrome; fill plan/counts shown.
- loading: Filling step x of y with moving progress; slow portal named, not frozen.
- empty: No fillable fields: plain empty result, nothing claimed filled.
- partial: Deterministic answers filled; AI/parked questions held back and counted.
- error: Sign-in page / robot check: stop plainly, candidate signs in; never bypass.
- success: Filled values read back from real controls; fields total/filled/parked + documents attached reported.
- recovery: Resume fill after sign-in/interruption without overwriting candidate edits.

### Step: Answer parked questions inline
- idle: Parked questions shown where they appear, with the form's own options.
- loading: Saving an answer shows pending then proof in place.
- empty: No parked questions: section absent/honest, not an error stack.
- partial: Some answered, some parked: counts update, duplicates shown once.
- error: Invalid answer refused plainly in place; other answers kept.
- success: Answer written to the real control and read back.
- recovery: Leave and return: answers persist; stale state never overwrites newer edits.

### Step: Trust check; candidate submits
- idle: Trust state idle until check runs; declarations unticked.
- loading: Checking words; blockers/warnings separated.
- empty: No application / unknown id: refused plainly, never ready (bit82 F1).
- partial: Warnings only: candidate decides, warnings stay visible.
- error: Blockers named with fixes; empty record/session never reads ready.
- success: Ready only for a real application passing checks; candidate presses Submit themselves.
- recovery: Fix blockers and re-check; Visaly never submits, even on retry/refresh.

Owner decision: [ ] Approve as written   [ ] Approve with changes below   [ ] Not yet
Changes / words you want instead: ______________________________________

## Find jobs and prepare applications (`06-jobs-apply`, tier Standard)

Goal: Choose roles, countries and a salary floor, see matching jobs newest-first, and prepare applications to review.

Card: quality/journey-cards/06-jobs-apply.md · sha256 bdbb0594418b… · Petty Bug Checklist UNPROVEN: 14/20 (rest mapped to existing tests, some partial — see card).

### Step: Set roles, countries, salary floor
- idle: Current choices shown; salary floor as typed.
- loading: Saving shows pending then proof; no silent keep of old value.
- empty: No choices yet: honest empty with first action.
- partial: Some choices saved, one refused: refused one named, rest kept.
- error: Invalid salary refused plainly (bit82 F2); one bad currency rejects the whole salary.
- success: Saved salary is the salary typed, read back from storage.
- recovery: Correct the value in place; unknown ids refuse plainly, never crash.

### Step: Find jobs
- idle: Search idle with last-run state honest.
- loading: Searching words; postings appear as read; slow boards named.
- empty: No jobs yet: honest empty, not a spinner forever.
- partial: Some boards read, failing board skipped and reported; rest still shown.
- error: Board refusal stops that board plainly; dropped page retried once then skipped.
- success: Jobs newest-first within tier; goal countries covered; shipped boards searched.
- recovery: Re-run/refresh keeps found jobs; restart resumes search at most twice, sending never auto-resumes.

### Step: Prepare applications
- idle: Job list idle with prepare action per job.
- loading: Preparing words with counts; queue state true (never 'queued' after vanishing).
- empty: Nothing prepared: honest empty queue.
- partial: Some prepared, some needs-you: each application filed where it stands.
- error: Preparation failure plain per application; others unaffected.
- success: Prepared application ready for card 05 review; sent only by candidate.
- recovery: Cancel unknown task is not ok (bit82 F2); cancel real task honestly, retry preserves prepared work.

Owner decision: [ ] Approve as written   [ ] Approve with changes below   [ ] Not yet
Changes / words you want instead: ______________________________________

## Open questions for the owner

1. Tiers: cards 01–05 Critical, 06 Standard — right, or is jobs/apply Critical too?
2. Performance budgets are targets, not measurements — acceptable as draft budgets?
3. Checklist UNPROVEN items (87/120 across cards at bit83 draft): which must be
   proven before the next release, and may any be marked N/A with your approval?
4. Reference screens marked TO CAPTURE: capture on your machines during the
   walkthrough, so approval is against real screens, not fixtures?
