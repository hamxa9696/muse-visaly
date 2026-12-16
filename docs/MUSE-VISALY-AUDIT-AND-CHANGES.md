# Visaly — audit and newer version (form filling)

Date: 16 December 2026. Scope: form filling only. No UI redesign; no UI files changed.

## What was audited

- Repository: `hamxa9696/visaly` (private), branch `main`,
  HEAD `4f29e5aae31f02a0e05040e700d008bec79c51ca`
  ("Question words read at points above the box…", 2026-12-16).
- Other branches seen (read-only listing, none touched): `autonomy-v2`, `poc/weak-writer`
  (same as main), `poc/wider-pool`, `poc/windows-port`, `windows-fixes`.
- Clone-equivalent via the GitHub API (a plain `git clone` has no credential in this
  shell): recursive git tree for HEAD, every blob downloaded and size-checked.
  432 blobs, 5,125,856 bytes, tree not truncated. Pristine snapshot kept at
  `~/workspace/visaly-v2/original/` and re-verified after all work: every file's git blob
  SHA still matches the manifest — the original was not edited.
- Working newer version: `~/workspace/visaly-v2/visaly-next/` (a copy; all changes there).
  Deliverable zip: `visaly-next.zip` beside this report.
- **GitHub was not written to**: no pushes, branches, PRs or issues. Read-only API calls only.

Prior work read first: `~/memory/topics/visaly.md` and the five `~/workspace/visaly-audit/`
notes (form-filling fixes, AI reliability, airtight roadmap, AI fallback/learning loop,
deep dive). Everything below was verified against today's code, not re-applied blindly.

## Already fixed upstream since the earlier audit (verified in current main)

Today's main already contains most of the earlier speed/smarts work and a large part of the
AI-reliability diagnosis. Credit where due — these were **not** redone:

- Cookie banners: decline patterns incl. Manage/Customise → decline, shadow DOM, many
  consent managers, accept-only handled after a second look (`fill.js declineCookies`).
- Apply buttons: semantic scoring with aria-labels/variants, similar-jobs rails penalised,
  learned labels, AI guide as fallback (`fill.js`, `forms.remember_start`).
- Adaptive form discovery, no fixed 5 s upload wait except Greenhouse presigned uploads,
  quick/short questions before essays, fuzzy fixed-choice matching with negation/polarity
  guards in both fillers (`bestOption` / `forms.option_match`).
- The 20 s timeout mismatch is largely gone: form AI runs as server jobs
  (`handoff._job`) that the helper polls (`fill.js askAI`, up to 330 s for answers), with
  in-flight deduplication by question key. No long request is given up on mid-call.
- Retry + fallback for the open form: a failed call is retried once, then the other writer
  is asked; a usage limit switches writer and is remembered for an hour (`hosts._reached`).
- Batch work yields to the open form (`hosts.form_waiting` / `_yield_to_form`); the form's
  call runs beside a running batch call. Honest progress from real call timings.
- Unknown-control operator: constrained DSL plan, strict validation, read-back, recipes by
  control kit with quarantine (`formlearn.py`, `handoff.operate`).
- Learning loop: structured episodes (`form_runs`/`field_events`), label aliases, option
  synonyms and site traits compiled by `ja forms learn`, `ja forms report`.
- Sensitive/legal/automation-check/referee questions never reach the AI; answers validated
  against evidence (invented numbers, links, non-options rejected); high-confidence short
  answers banked, essays never banked.

## Remaining failures found in current main (the "AI breaks / does not respond" report)

Proved with a mock-AI bench against the pristine snapshot (no real AI called):

| Scenario | Original main | visaly-next |
| --- | --- | --- |
| AI call times out during answering | **`HostError` raised out of `screening.resolve` — the whole fill breaks**, deterministic answers lost | Parks only that batch with a reason; deterministic answers still fill |
| One wrong answer + one good answer in a batch | After 3 calls, **both answers lost**, both parked | Good answer salvaged and filled; wrong one parked |
| 10 short + 2 essay questions | 1 call, standard tier, all-or-nothing | 3 calls (`small`, `small`, `standard`), each isolated |

Root causes, in impact order:

1. **`screening.resolve` caught only `TaskFailed`.** A host timeout/crash/limit
   (`HostError`/`HostLimit`) propagated and broke the fill — exactly "the system breaks
   even when AI is filling" / "AI sometimes does not respond".
2. **All-or-nothing validation.** One invalid answer (non-option, invented number, too
   long, missing/extra key) invalidated the whole batch after three tier attempts.
3. **All-or-nothing batches.** Short questions and essays in one call (standard tier if any
   textarea), up to 40 questions: one slow/failing call sank or stalled everything, and the
   payload was as large as possible.
4. **A single lost reply ended the wait.** `askAI` returned `null` on the first silence,
   and a failed job was handed out as `null` and forgotten — the helper gave up while the
   budget (330 s) remained. A collected job answer was also forgotten immediately, so a
   lost reply meant asking the AI twice.
5. **Timeouts were retried on the same writer** (another up-to-300 s wait), and a writer
   that kept failing was tried first on every form. No circuit breaker.
6. **One AI call at a time for the whole helper** (`_asking` lock): a slow answer batch
   queued the small button/choice questions behind it.
7. **Low-confidence choices were filled silently** (only banking was gated).
8. **No local-model fallback** for form picking jobs, despite a ready local model existing
   for reading/writing. Signed-out/limited cloud writer = no AI help at all.
9. **Automatic sender (`forms.fill`)**: one refusing control raised and stopped the rest of
   the form; no read-back verification before Submit; `await_fields` fully inspected
   (opening listboxes) once a second.
10. **Browser filler read-back** only restored wiped (empty) values; a value the page
    rewrote into something else was still counted as filled.

## Changes made (visaly-next only)

### Robustness first

- `src/ja/screening.py`
  - Host failure (timeout/crash/limit) parks only its batch (`ai_failed` in the report,
    plain-language `why`), deterministic answers still fill, and the questions are **not**
    recorded as unknown — they are asked again next form.
  - Per-question validation with salvage: bad answers are named for the retry, good answers
    are kept even if every retry still carries a bad one. Missing/extra/duplicate keys no
    longer sink the batch.
  - Small isolated batches: short questions apart from essays, ≤8 short / ≤3 written per
    call, short batches on the small tier. Trade-off: a large form makes more, smaller
    calls (see bench table) — each is faster, cheaper-tier, and independently failable.
  - Confidence gate: a low-confidence choice/number/date is parked for the candidate with
    the reason said plainly (`LOW_CONFIDENCE`), never filled or banked. Essays unchanged
    (kept for review, never banked).
- `src/ja/hosts.py`
  - `HostTimeout` distinguished from other host errors; a timeout is never retried on the
    same writer — it goes straight to the fallback. Crash retry keeps a short growing pause.
  - Circuit breaker: a writer failing twice in a row is passed over for 3 minutes, then
    probed; success resets it; `hosts.ready()` says so in candidate words. Timeout outcomes
    are logged as `timeout` in `agent_calls`.
- `src/ja/web/handoff.py` + `src/ja/web/app.py` + `src/ja/web/fill.js`
  - Jobs say `{"failed": true}` instead of silence; failed/busy results are forgotten
    quickly so asking again retries. A finished answer stays collectable for 30 s, keyed by
    a per-ask nonce from the helper: polls/lost replies rejoin the same job, a genuinely
    new ask is never served a stale answer (this distinction is regression-tested — a cached
    "busy" answer initially broke the busy-retry browser test and was fixed).
  - `askAI` tolerates lost replies and one failed job within its budget; only a helper that
    never answers at all (4 silences before any "still working") gives up early.
  - At most two form AI calls at once (bounded semaphore instead of one lock).
  - `more()` keeps aliased/deterministic answers when the resolver raises; `form_waiting`
    is always cleared. Guide failures park instead of breaking.
  - Local-model fallback for the two picking jobs (`choose_option`, `guide_browser`) when
    the cloud writer is absent or picks nothing: same validators, enumerated choices only,
    so a wrong local pick can only park a field. Answering/operating stay cloud-only.
- `src/ja/web/fill.js` read-back: a value rewritten by the page into something else is
  written once more; if it still will not hold, the field is listed as left (outlined,
  reason given), never counted as filled. Formatting-only changes (phone spacing, case,
  truncation) are accepted. New `low_confidence` episode reason code for the learning log.
- `src/ja/forms.py` (automatic sender): per-control isolation (one refusal never stops the
  form), quick controls first / uploads and opening lists last, read-back verification with
  one retry, required controls that would not take their answer park the walk instead of
  submitting blind. `await_fields` polls a light field count every 250 ms and fully
  inspects only once boxes exist.
- `docs/FORM-FILLING.md`: new "When the AI does not answer, or answers badly" section;
  batch description updated.

### Files changed

Code: `src/ja/screening.py`, `src/ja/hosts.py`, `src/ja/forms.py`, `src/ja/web/handoff.py`,
`src/ja/web/app.py`, `src/ja/web/fill.js` (`skill/scripts` is a symlink to `src/ja`, so the
skill gets the same code). Docs: `docs/FORM-FILLING.md`.
Tests: new `tests/test_form_robustness.py` (11 tests); `tests/test_screening.py`,
`tests/test_form_ai.py`, `tests/test_ai_turns.py` updated where behaviour intentionally
changed (batch splitting, local fallback, breaker isolation).
No UI files changed. No new dependencies. No platform-specific code added (Mac/Windows parity
preserved; local fallback uses the existing MLX/Ollama paths).

## Test evidence

Environment: Linux VM, Python 3.12 venv with the project's deps, Playwright Chromium.
Mock AI everywhere; no real external AI service was called.

| Suite | Original main (baseline) | visaly-next |
| --- | --- | --- |
| Full suite, no browser rendering | 642 ran, 1 error, 110 skipped | **653 ran, 1 error, 110 skipped** |
| Form-filling bench (`JA_TEST_RENDER=1`) | 7/7 pages, **45/45 controls** | 7/7 pages, **45/45 controls** |
| Browser filler + apply routes + forms | — (see notes) | 125 ran: 115 passed, 8 walker errors, 2 filler errors → after busy-cache fix, 1 of the 2 passes; the other also fails on pristine original |

Notes on the non-passing tests (all pre-existing/environmental, none introduced):

- The 1 full-suite error (`test_web_batch_writes`, "No candidate is set up yet") fails
  identically on original and visaly-next in this environment.
- The 8 `GenericWalkerTests` errors are Chromium refusing its sandbox as root in this VM
  (`Running as root without --no-sandbox is not supported`); product code correctly keeps
  `chromium_sandbox=True`. These need a non-root machine (the user's Mac/Windows) to run.
- `test_a_step_whose_boxes_are_drawn_again_is_still_filled` times out on the pristine
  original in this environment too (verified by running it alone against `original/`).
- `test_when_the_ai_is_busy_the_question_is_asked_again_and_filled` initially failed due to
  the new job grace caching a "busy" result; fixed (busy/failed results are not kept, plus
  per-ask nonce) and now passes. This is why the grace design is nonce-keyed.

New regression tests (`tests/test_form_robustness.py`, all passing) cover: AI timeout parks
only its questions and keeps deterministic answers; one wrong answer does not sink good
ones; low-confidence choice parked/not banked; failing short batch does not sink the essay;
timeout not retried on same writer; circuit breaker pass-over and probe; job answer
re-collectable after a lost reply; failed job says so and retry works; busy answer not kept;
one refusing control never stops the rest of the form; local pick outside offered choices
refused. `node --check src/ja/web/fill.js` and Python compile checks pass. Ruff was not
available in the venv, so lint was not run.

## How to run / verify

```bash
unzip visaly-next.zip && cd visaly-next
python3 -m venv .venv && .venv/bin/pip install -e ".[render,web]"
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests          # 653 tests
JA_TEST_RENDER=1 PYTHONPATH=src:tests .venv/bin/python -m unittest test_bench   # 45/45
PYTHONPATH=src:tests .venv/bin/python -m unittest test_form_robustness -v       # new tests
```

To try it as the app, follow the repo's own installer (`./install.sh` on Mac/Linux,
`install.ps1` on Windows) from the unzipped folder — do not install a second copy beside an
existing Visaly; replace/upgrade the existing checkout instead, after backing it up. Nothing
here has been pushed to GitHub; merging is the owner's decision.

## Known limits / next steps

- Worst-case AI latency is still bounded by the CLI timeout (300 s in `routing.yaml`) times
  attempts; the helper budget (330 s answers / 200 s guide/choose/operate) can still expire
  before a pathological retry chain finishes — but now it parks cleanly with reasons, the
  job result remains collectable, and deterministic fields are already filled. A per-role
  server deadline that cuts attempts to fit the helper budget is the natural next step.
- Batch splitting trades call count for isolation (10 short + 2 essays: 1 → 3 calls, but on
  cheaper tiers). If writer rate limits bite, raise the short-batch cap from 8.
- Low-confidence gating will park some choices the AI would have got right; that is the
  airtight trade-off, and the candidate sees exactly which and why.
- Local fallback covers picking jobs only, and only when the local model is already set up;
  it has no hard timeout on the MLX path (same as existing local reading). Answering with
  the local model was deliberately not added (quality/evidence risk).
- Cross-origin iframes, closed shadow roots, sign-in walls and CAPTCHAs still stop/park by
  design. Novel controls still go through the operator/recipe loop.
- Browser walker tests and the redraw test need re-running on the user's Mac/Windows
  (non-root) to confirm green there; they cannot pass in this VM for sandbox reasons.
- Not done (out of scope / already upstream): UI beautification, broader product changes,
  saved real-form corpus, preflight question APIs for more ATS platforms.

## Update: muse-visaly repo (2026-12-16)

At the user's direction, this work now lives in the private repo
`hamxa9696/muse-visaly` — the Muse working repo, where only Muse makes
changes — so its fix quality can be compared against the original
`hamxa9696/visaly` (Claude's repo, untouched by Muse).

- Base moved from audited `4f29e5a` to original `main`
  `ad76327d019501492361de8b6a031e5d67238ca6`. Upstream changes in between:
  `src/ja/web/fill.js` and `tests/test_filler.py` only.
- Muse's robustness fixes were 3-way merged onto that base with **no
  conflicts**; upstream's newest fill.js behaviour is preserved. No fix had
  already landed upstream, so none was dropped.
- Complete standalone product: every file from the original is present
  (432 blobs incl. the `skill/scripts -> ../src/ja` symlink), plus
  `MUSE-VISALY.md`, this audit doc, and `tests/test_form_robustness.py`.
- Repo references updated for standalone running: `bootstrap.ps1` default
  repo and raw URL, `README.md` and `docs/INSTALL.md` clone URLs now point
  at `hamxa9696/muse-visaly`. Nothing else in installers changed.
