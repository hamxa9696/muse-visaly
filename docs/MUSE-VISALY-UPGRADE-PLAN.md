# Muse Visaly — upgrade plan (Lego, one bit at a time)

Repo: `hamxa9696/muse-visaly` (private). Only Muse works in this repo, at the
user's direction. Original `hamxa9696/visaly` (Claude's) stays untouched, so
fix quality can be compared side by side.

## The goal, in one sentence

Wherever a form sits — public page, behind a login, behind SSO/2FA, in an
iframe, in a multi-step portal — the **worker** (deterministic, non-AI) fills
everything it can, the **AI is only the backup** for what the worker cannot
decide, and nothing is ever missed silently or lost when life interrupts
(login an hour later, session expiry, browser closed, AI silent).

## Rules of execution (user's instruction, 2026-12-16)

1. One small bit at a time. No hurrying, no big-bang rewrites.
2. Each bit covers all its cases and edge cases before it is called done.
3. Each bit integrates seamlessly with what exists — Lego on Lego.
4. Each bit ships as its own commit to muse-visaly with tests proving it,
   and a plain-words report to the user. Only then does the next bit start.
5. Boundaries never move: Muse never handles passwords, never bypasses
   CAPTCHA/robot checks, never auto-submits. The candidate logs in
   themselves; the worker resumes around them.

## Where we start (already true today)

- Complete standalone product + robustness fixes (AI timeout/crash parks
  only its batch, per-question salvage, small batches, circuit breaker,
  low-confidence parking, local-model fallback, read-back verification).
- Portal login exists (`ja portal login`, persistent browser profile per
  portal/host); sign-in walls park as `NEEDS_ACCOUNT`; digest tells the
  candidate to sign in once and run `ja retry` manually.
- Question taxonomy, answer bank, site recipes, learning episodes, bench
  45/45 controls, 654 tests.

The gaps this plan closes, in order:

---

## Bit 1 — Resumable fill sessions: login whenever, fill automatically — DONE

**Problem.** Today a form behind a login parks and waits for a manual
`ja retry`. If the candidate logs in an hour later (or tomorrow), nothing
notices. Session expiry mid-form, browser closed, or app restarted can lose
the thread of what was filled, what was parked, and why.

**Build.**
- A durable *fill session* record per application: target URL/portal/host,
  state machine (`ready → filling → waiting-login → waiting-user →
  verifying → done/parked`), answers prepared, fields filled/parked with
  reasons, step reached, timestamps, expiry. Survives app/browser restart.
- Login-wall detection as a first-class state, not an error: sign-in form,
  SSO redirect, 2FA/email-code screen, account-creation wall, session-expired
  bounce — each recognised, parked with a plain reason, candidate notified
  once (not nagged).
- A watcher: when the candidate completes login in the portal browser
  (whenever that is — minutes or hours later), detect the authenticated
  state and **automatically resume filling** from the saved session —
  worker first, AI only for undecided questions — without re-asking
  answered questions or re-filling verified fields.
- Idempotent resume: re-entering a half-filled form reconciles page state
  vs session record (page kept values / page wiped values / new conditional
  fields appeared) before writing anything.

**Cases & edge cases.** Login before starting; login mid-form; session
expires between steps; SSO in a popup/new tab; 2FA; email verification
link; account must be created first; wrong account logged in; portal logs
out after N minutes idle; browser closed while waiting; app restarted
while waiting; candidate logs in but navigates away; form URL changes
after login; multiple applications waiting on the same portal login (one
login unblocks all, filled in order, no stampede); candidate never logs
in (session expires gracefully, answers kept in bank).

**Done when.** Tests simulate: park at login wall → time passes → login
completes → fill resumes and completes with no manual retry and no lost
answers; expiry/restart variants; multi-application unblock. Pushed as one
commit; report to user.

**Status: done** (`tests/test_fill_sessions.py`; see `docs/FORM-FILLING.md`,
"Resumable fill sessions"). Durable `fill_sessions` record, gate classification,
slow-poll watcher with heartbeat, durable pending on any later page load,
single-flight claim, same-host queue, week-long expiry. Next: Bit 2.

## Bit 2 — Completeness accounting: no field missed silently — DONE

**Build.** Three independent inventories of every page/step (DOM walk incl.
open shadow DOM + iframes; accessibility tree; keyboard tab order),
reconciled. Every interactive element gets a disposition: filled / parked
with reason / honeypot / not-a-question. A step is "done" only when
inventories agree and no required field is unaccounted for. Disagreements
become parked items for the candidate, never silent skips.

**Cases.** Canvas/div-soup controls, closed shadow roots, cross-origin
iframes (park with reason + vision rescue later), conditionally revealed
fields, re-rendered steps, virtualised lists, fields appearing after
upload/parse, duplicate labels, hidden-but-required traps.

**Done (2026-12-16).** `src/ja/ledger.py` reconciles three inventories
(DOM incl. open shadow/same-origin iframes; accessibility roles+names
computed in-page — the helper has no CDP and one collector judges both fill
paths; keyboard tab order) collected by `LEDGER_JS` in `src/ja/forms.py`.
Every element dispositioned filled/parked/honeypot/not-a-question/
uninspectable; disagreements park with plain reasons; required unaccounted
blocks the filled verdict on the card, in the fill session (recorded parked,
never done; summary persisted, migration 0012) and in the automatic walker
(no advance/submit over an unread control). Groups/composites count once,
duplicate labels stay separate, signature pads park, login gates still win.
Evidence: 11 new tests (`tests/test_ledger.py`, incl. real-Chromium fixture
with closed component, cross-origin frame, honeypot, div-soup, signature,
conditional reveal); full suite 675 ran / 1 pre-existing error / 112 skipped
(baseline 664/1/111); bench 45/45; inventory overhead ~5–11 ms/step on bench
pages, no fixed sleeps added. Limit: a plain-div click handler with no role
or tab stop is invisible to all three inventories (Bit 8 vision rescue).
Next: Bit 3.

## Bit 3 — The form zoo: proof, per control kit and ATS — DONE

**Build.** Fixture pages reproducing each kit's real behaviour (native,
React Select, MUI, Ant Design, Radix, Headless UI, Chakra, PrimeReact,
Select2, datepickers, intl-tel-input, rich text, dropzones) and each ATS
shape (Greenhouse, Lever, Ashby, Workday, SmartRecruiters, iCIMS, Taleo,
SuccessFactors, Workable, BambooHR). CI gate: inventory finds 100% of
controls; worker fills or parks each with a reason; read-back verifies.

**Cases.** Searchable/async dropdowns, type-ahead from server, masked
inputs, segmented date/phone, multi-select chips, yes/no button pairs,
add-another blocks, file upload variants, signature pads (park).

**Evidence.** `tests/zoo/`: 21 fixtures (11 kit/dynamic, 10 ATS), 123
expected controls, manifest-indexed, self-contained vanilla JS (no CDN or
vendored framework), fictional profile only. Gate in `tests/test_zoo.py`
(real Chromium under `JA_TEST_RENDER`, CI render step on Windows/Mac):
ledger inventory finds 100% of expected controls per fixture, values read
back from page state, required signature parks and blocks the filled
verdict, Submit never pressed. Driver/ledger fixes the zoo forced are
listed in `docs/FORM-FILLING.md` (dropdown-heavy form detection,
multi-selects and tick groups taking every named choice, switches,
sliders, readonly calendar picking, segmented dates, intl-tel dial-code
choice, virtualised-list scrolling, ledger naming for list buttons /
pressed groups / uploads / signature). Limit: faithful simulations, not
live kits/ATS. Next: Bit 4.

## Bit 4 — Smarter question understanding (worker first, AI backup) — DONE

**Build.** Local embedding paraphrase matching (Model2Vec/fastembed) over
the taxonomy + answer bank, multilingual patterns refreshed from
Chromium/Firefox autofill heuristics, libphonenumber/Babel value
formatting, negative/compound question guards extended. AI called only
below a confidence threshold; every AI answer verified, banked with
provenance, and turned into a worker rule where safe (learning loop).

**Cases.** Negations, double questions, referee/other-person fields,
diversity questions, salary/notice variants, work-authorisation per
country, language variants (DE/FR/ES/NL…), coded field names, label-less
fields, placeholder-only fields.

**Evidence.** Self-contained paraphrase matcher (`src/ja/understand.py`:
synonym/multilingual canonicalisation, TF-IDF word/char n-grams +
RapidFuzz over taxonomy prototypes; no model download — offline/8 GB
installer safety, embedding swap behind the same interface later),
explicit thresholds/margins, strict bank paraphrase reuse with section
guard, DE/FR/ES/NL rule + fieldkind patterns, value formatting
(`src/ja/values.py`: phone/date/salary/country), learning loop with
provenance and retirement on refusal, never learning essay/diversity/
legal/other-person answers. Labelled bench (`tests/paraphrase_cases.py`):
worker-only 37/97 (38.1%) → 97/97, wrong fills 0, trap false-fills 0;
further 35 variants 14/35 → 35/35 (sets used while tuning). Full suite
710 ran / 1 pre-existing error / 133 skipped (baseline 699/1/133);
bench + zoo render gate passed. Next: Bit 5.

## Bit 5 — Faster: prepare ahead, never wait on fixed timers — DONE

**Build.** Answers prepared ahead of opening the form (ahead.py extended);
quick-fields-first ordering; parallel AI batches with isolation (done);
event-driven waits only (mutation/visibility), zero fixed sleeps on the
happy path; recipe-guided navigation for known hosts; timing budget per
step with honest reporting when a portal is slow.

**Cases.** Slow portals, presigned uploads, CV-parse prefill overwriting,
rate limits, animations, lazy-loaded steps, network stalls.

**Done.** `until`/`quiet` event-driven waits across fill.js (lists, picks,
datepickers, ticks, suggestions, errors, operator, read-back, find-form
and login-gate mutation wake, later-round mutation wake + heartbeat);
walker DOM-quiet settle instead of networkidle; early-exit polls in
portal/handoff/formcheck; remaining fixed waits justified in place
(AI poll, failure/rate-limit backoff, learned upload site, presigned
settle). Prepare-ahead for every written application: published questions
or the likely-question set, fingerprint invalidation on profile/CV/job
change, strict paraphrase reuse, likely-unanswered never remembered as
unknown. Quick-fields-first (files last, against CV-parse overwrite).
Timing recorded per fill; slow portal said plainly on the card.
Measured same machine/fixtures: zoo subset 24.1s → 15.9/16.0s (−34%),
bench suite 33.0→27.8s at 45/45, full zoo 55.0s/21 fixtures all held or
parked. Full suite 717 ran / 1 pre-existing error / 133 skipped
(baseline 710/1/133). Next: Bit 6.

## Bit 6 — Getting to the form: cookies, overlays, Apply routes — DONE

**Build.** Consent-O-Matic rule import (200+ CMPs) for cookie banners;
overlay/chat/newsletter dismissal rules; Apply-button scoring extended
with learned per-host labels; redirect/SSO/new-tab route tracking tied to
the Bit 1 session.

**Cases.** Reject hidden behind Manage, accept-only banners, geo walls,
age gates (park), paywalls (park), similar-jobs rails, Apply via email/
external ATS handoff.

**Done.** Licence checked first: Consent-O-Matic's repository carries no
licence we could verify, so no rules/data were copied; the detector/method
approach was implemented in Visaly's own code (`src/ja/gettoform.py`:
CMP fingerprints for OneTrust, CookieBot, UserCentrics, Didomi, TrustArc,
Sourcepoint, Quantcast, Civic, Osano, Termly, Iubenda, CookieYes,
Complianz, Borlabs, Axeptio, Tarteaucitron, Klaro, CookieScript,
ConsentManager, Funding Choices, Securiti, Ketch). Decline-first in both
the helper (fill.js) and the automatic walker (forms.py): Manage layers
followed up to three deep, optional toggles turned off before saving,
necessary toggles untouched, banners in shadow roots and same-origin
frames, reappearing banners re-answered after sign-in/steps. Accept only
when an accept-only banner actually blocks the form; a corner notice is
left for the candidate and the form filled around it. Consent outcome
remembered per host in the site recipe. Non-essential overlays
(newsletter/job-alert, chat, app-install, survey/feedback) dismissed by
their own close control; form/sign-in/code/consent/validation dialogs
never. Route stops park plainly with the Bit 1 session: already applied,
expired, email-apply (address named), age gate, paywall, geo wall.
Apply scoring: sticky-header/mobile-menu Apply counted down not out,
mailto never pressed, more ATS hosts recognised, manual over
LinkedIn/Indeed and similar-jobs rails unchanged. Fixtures: OneTrust
toggles, two-layer CookieBot manage, iframe banner, corner vs blocking
accept-only, newsletter over Apply, sticky Apply, double Apply,
already-applied/expired/email postings (tests/test_gettoform.py,
tests/test_filler.py, tests/test_apply_routes.py). Full suite 734 ran /
1 pre-existing error / 146 skipped (baseline 717/1/133; +17 tests, 13 of
them browser-gated); bench+zoo render gate 31 tests OK, zoo 21 fixtures
all held or parked. Next: Bit 7.

## Bit 7 — Multi-step & conditional forms end-to-end

**Build.** Step graph per session: steps seen, fields per step, conditional
branches taken; back-navigation without losing answers; progress saved per
step (Bit 1); final verification sweep across all steps before the card
says "filled"; submit always left to the candidate.

**Cases.** Branching by answer, steps added/removed dynamically, validation
errors returning to earlier steps, save-and-continue portals, draft expiry.

**Done.** `src/ja/steps.py` is the shared pure reading of a form as a state
machine: progress ("Step 2 of 5", %, DE/FR/NL/ES), navigation words told
apart (next/back/save-and-exit/edit/submit), review and draft recognition,
the step graph (steps in order, per-step dispositions, branch choices,
timing; a changed branch answer marks later steps stale until re-seen),
conditional diffs (revealed/hidden/newly-required/dependent options),
validation routing with safe format-only fixes, the review sweep, and
add-another arithmetic (never removes, duplicates refused). The graph is
kept with the Bit 1 fill session (migration 0013, labels/dispositions
only); a stale step, a required parked box, or a review mismatch blocks
"done" exactly as a required unaccounted box does, and the card says
"Step 2 of 3" and "press Next yourself" instead of always saying Submit.
Helper: conditional rounds fill reveals on the same step, dependent lists
are retried when their choices arrive, validation shown after Next is
routed to its fields, the review step is swept against what was filled,
add-another blocks are opened to match the profile entries, a sparse
first step ("Step 1 of 3" + Next) is recognised as the form, and a changed
branch answer un-handles later steps so they are checked again. Walker:
conditional rounds per step, add-another with per-entry values, validation
errors tied to fields (format fixed once, earlier-step errors go Back,
bounded), review mismatch parks before Submit, a review step whose only
button says "Continue" is never pressed, expiry between steps parks
waiting-login with the graph kept, loops and long forms (20 steps) handled.
Proof: tests/test_steps.py (21 tests; 7 walker fixtures in real Chromium —
conditional+dependent, validation fix, review mismatch, review Continue,
add-another, expiry mid-step, 8 steps + review) and zoo fixture
flow-multistep (branching, conditional reveal, dependent country->state,
progress card; 6/6). Full suite 756 ran / 1 pre-existing error / 154
skipped (baseline 734/1/146; +22 tests); bench 45/45 and zoo 22 fixtures
all held or parked, Submit never pressed by the helper. Honest limits:
review summaries that abbreviate or rename labels are listed not-shown,
not failed; edit-from-review is the candidate's press in the helper (the
walker parks on mismatch); walker browser tests need a sandbox-capable
machine (CI Mac/Windows) — locally verified with sandbox off in a throwaway
copy, product code unchanged. Next: Bit 8.

## Bit 8 — Vision rescue for the leftovers — DONE

**Build.** When inventories disagree or a required control has no semantics:
screenshot → AI writer (or OmniParser locally if justified) to identify the
control; action still executed and verified by the worker; result learned
as a kit fingerprint so next time is deterministic.

**Cases.** Canvas forms, image-only labels, closed shadow DOM, cross-origin
embedded forms, PDF AcroForms.

**Done.** `src/ja/vision.py`: only ledger leftovers (unread/uninspectable/
disagreement, required first, ≤3/step, ≤6 calls, after the worker pass);
signature/robot/sign-in/2FA/sensitive/other-person/honeypot never touched.
Crop of the one control only, in memory, to the candidate's own writer CLI
(`hosts.invoke_vision`, temp file deleted with the call), never stored or
logged, answer never sent; local writer is text-only so no local vision and
no OmniParser download (not justified on 8 GB); no vision ⇒ parks "needs
your eyes" (the helper path, which cannot screenshot the candidate's tab,
parks the same way). Proposal strictly validated (confidence ≥0.75,
crop-relative points); worker matches its own answer via the normal
resolver, executes click/type, verifies page-state change + ledger
re-check (verified drawn box counts filled, signature never); hallucination
parks, nothing sent, no blind retry; dropdown gets one second look;
geometry re-read after scroll. Verified rescue learned as kit fingerprint
(structure + relative click, no words/answers) in the host recipe, operated
without vision next time only for the same answer, quarantined after two
verification failures. Proof: tests/test_vision.py (18 tests incl.
real-Chromium div-soup + canvas rating rescued/learned/second-run-without-
vision, hallucination parks, privacy/crop-deletion) and zoo fixture
kit-drawn. Full suite 775 ran / 1 pre-existing error / 158 skipped (baseline
756/1/154; +19); zoo 23 fixtures held or parked, bench 45/45. Limits: real
vision-model quality untested (stub proposer), state-change verification
cannot prove the *right* change, cross-origin iframe inner state unreadable,
walker browser tests need sandbox-capable CI machine (locally sandbox-off
throwaway copy). Next: Bit 9.

## Bit 9 — The learning database (structure only, opt-in) — DONE

**Build.** Every form seen becomes anonymised structure: wording → question
kind, kit fingerprint → verified driver steps, host → recipe, failure →
resolution. Local first; opt-in sharing so one candidate's weird form
becomes everyone's coverage. This is the universal database, grown from
real forms.

**Cases.** Privacy (no candidate data ever), poisoning/bad rules (verified
outcomes only, confidence decay), versioning, rollback of a bad rule.

**Done.** `src/ja/structure.py` + migration 0014: one structure-only record
in the candidate's own `profile.db` — wording kept only as a hash → question
kind, kit fingerprint → driver steps with the answer always the placeholder
`ANSWER` (worded plans stay local recipes), host → trait. No answer,
candidate value, prose, screenshot or URL is stored; host only where the
lesson is per-site. Sensitive kinds/wordings (diversity, legal, salary, work
authorisation, essays, other-person, robot checks) are never learned,
shared or applied. Lessons come from verified outcomes only (field read
back filled, recipe worked, compiler trait; candidate-changed/refused counts
against, one lesson per question per form). The worker consults structure
after rules and paraphrase, before the AI (`screening.resolve` source
`learned`); kit drivers join operator recipes under the candidate's own.
Confidence decays since last verified (half-life a year, clock skew clamped),
success reinforces, two failures quarantine (one for imported knowledge not
yet verified here), conflicting kinds are ambiguous and teach nothing.
Sharing is off by default and file-based: Settings toggle + plain-words
summary, export preview, pack download, pack import, forget site/all;
`ja forms structure|sharing|export-structure|import-structure|
forget-structure`. Packs are allowlisted and re-validated entry by entry
(question lessons host-free as hashes; only verified, in-use lessons leave;
email/URL/long-number/token/query-shaped strings refuse the entry). Import
checks format/version, caps size and entries, refuses extra keys (smuggled
labels/answers), sensitive kinds, non-host hosts and non-`ANSWER` drivers,
caps counts, clamps future dates; imported knowledge starts below own,
never overrides it, and is never re-exported. Nothing is uploaded; no
server. Proof: tests/test_structure.py (16 tests: hash-only wording,
sensitive refusal, episode teaching, decay/quarantine/clock skew, conflict
ambiguity, worker-without-AI, kit drivers, sharing gate, export scrub and
preview, unverified not exported, import below own and first-failure
quarantine, own stands and duplicates merge, poisoned entries refused one
by one, pack shape/version/size caps, imported kit used then quarantined,
summary/forget). Full suite 791 ran / 1 pre-existing error / 158 skipped
(baseline 775/1/158; +16); bench+zoo render gate 33 tests OK, zoo 23
fixtures held or parked. Limits: structure packs only help where wording
hashes and kit fingerprints match exactly (paraphrase still covers variants);
no live pack exchange between real candidates has been tested; imported
lessons still need a local verified outcome to be trusted after a failure.
Next: Bit 10.

## Bit 10 — Candidate experience: the card always tells the truth — DONE

**Build.** One clear status per application (filling / waiting for your
login / waiting for your answer / filled — check these / parked — here's
why), AI-written answers marked, one-tap resume/answer, digest that groups
by portal login. Beautify current UI only; never redesign it.

**Cases.** Many applications at once, stale waits, conflicting states,
accessibility of the card itself.

**Done.** `src/ja/status.py` is the one truthful status model derived from
the fill session, ledger and step graph, shared by the in-page card
(mirrored headlines/rules in fill.js), the Application desk, the queue
card, the panel and the digest, so surfaces cannot disagree:
waiting-login (gate kind in plain words, resumes itself, hour-later
wording, queue position behind one portal sign-in), filling (step x of y),
waiting-ai, slow-portal (named once, inside the same message),
filled-check, left-for-you (grouped plain reasons, long lists collapsed
with counts), route-stop, expired (answers kept) and error/disconnected
(never green). Hard rule enforced in the model and the card: no surface
says filled/done while a required box is parked, unaccounted or
uninspectable, a step is stale, the review page disagrees or the CV would
not attach — fixing, among others, the slow-portal note overwriting the
left-for-you card and the robot-check card claiming the form was filled.
AI answers marked everywhere; one-tap resume/open, inline answers and AI
edits (`src/ja/inline.py`: candidate provenance, edit wins, merged into
session + prepared answers so open forms fill live and nothing is
re-asked; sensitive/legal/other-person answers never banked, guarded in
`screening.remember` itself; clearing re-parks honestly), retry,
forget-learning for the site, set-aside; all idempotent and under the
Bit 1 single-flight claim. Digest: one message per state change, grouped
by portal/reason, fingerprint no-nag across digests. Accessibility:
visible keyboard focus, reading-order focus, polite aria-live once per
change (panel redraws only on change), contrast-darkened small text,
prefers-reduced-motion in card/panel/desk, plain language; UI beautified
only within the existing identity. DE/FR/ES/NL card strings deliberately
not half-done: there is no UI i18n pattern to extend, so one language is
kept consistently and the gap documented in docs/FORM-FILLING.md. Proof:
tests/test_status.py (24 tests); full suite 815 ran / 1 pre-existing
error / 158 skipped (baseline 791/1/158); bench 45/45, zoo 23 fixtures
held or parked, render gate 33 tests OK; web bundle rebuilt. Limits: card
mirrors the model in JS (same headlines by test, not by construction), no
real screen-reader session run here, UI English only.

---

## Overall completion — Bits 1–10

All ten bits are done, each as its own commit to muse-visaly main, tested
and reported before the next began. Boundaries held throughout: never
passwords or codes, never CAPTCHA/robot bypass, never auto-submit;
worker first, AI backup; Mac+Windows parity; candidate data never in the
repo; original `hamxa9696/visaly` untouched.

| Bit | What | Commit |
|---|---|---|
| 1 | Resumable fill sessions: login whenever, fill automatically | `10c5e469f2c1527b30cbfa8ad2b2bb1e53fde857` |
| 2 | Completeness accounting: no field missed silently | `03233c3eba48518cdf51c0a7028366c234395646` |
| 3 | The form zoo: proof per control kit and ATS | `0aa4f2e3f63bb308b25fdffea11e7ee258189d79` |
| 4 | Smarter question understanding, worker first | `7fd2c64c762954f9e702637b21816e66c6d21fa7` |
| 5 | Faster: prepare ahead, never wait on fixed timers | `215f295a1def6add0bef0a8c5d6d0ca5b302aae7` |
| 6 | Getting to the form: consent, overlays, Apply routes | `28811dfe506f63477fcd5a6017057b30e792ff30` |
| 7 | Multi-step & conditional forms end-to-end | `983f4230b8d6abb6505699e0a465205bc5213a75` |
| 8 | Vision rescue for the leftovers | `4ab3230249116a270cd02767929d387aa3689d23` |
| 9 | The learning database (structure only, opt-in) | `be8e963d420bdf749d43a3a7d93ec798ca5d90db` |
| 10 | Candidate experience: the card always tells the truth | this commit |

---

## Order and pacing

Bits run in the order above because each is the Lego base for the next:
sessions (1) make everything resumable; accounting (2) makes it provably
complete; the zoo (3) proves it per kit; understanding (4) and speed (5)
make the worker smarter/faster so AI is rarer; routes (6), multi-step (7),
vision (8), learning (9), experience (10) widen and polish.

After each bit: tests green, commit pushed to muse-visaly, plain-words
report, user can compare against Claude's repo at any point. If a bit
reveals a better order, the plan is updated in the repo before proceeding.

---

## Upstream sync — 2026-12-16 (visaly `48b74a1f`)

Original `hamxa9696/visaly` moved four commits past the muse-visaly base
`ad76327d`. All four were read diff-by-diff and adopted, adapted to the
Bits 1–10 architecture and guardrails; nothing was skipped, and no Bit
behaviour was overwritten:

| Upstream | Adopted as |
|---|---|
| `0728f3aa` framed text editors; "Title" Mr/Ms; "Fill the rest with the AI" | Same-site iframe editors read/written in walker + helper, labelled from the editor's hidden textarea; honorific Title from the candidate's own stated gender only, never guessed; candidate-pressed best-guess button — low-confidence answers outlined as the AI's, never banked, learned or kept with the application |
| `ce67dbac` later pages filled, also in a new tab | Handed-over form followed for a day by site; a later asking page (same/new tab) fills from the same answers; thank-you pages only watched; stops at once if the job is sent or declined |
| `7019cf4d` firewall wording known as a block | CV-Library/Cloudflare-style block phrases stop the fill at once, page left to the candidate; nothing tries to get past |
| `48b74a1f` decline a waiting job with a reason | Decline select on desk + panel with reason taxonomy, undo restores the exact prior state, already-sent jobs cannot be declined; built on Bit 10's dismiss so every list/run already excludes it |

Synced to upstream main `48b74a1f9987bf424237433da1c731841dca625a`.

---

## Bits 11–18 — approved by the user 2026-12-16

Bits 1–10 are fixture-proven. Bits 11–18 take Visaly from proven-on-
fixtures to proven-and-hardened on live forms, then widen what a "form"
can be. Same rules of execution, same boundaries: never passwords or
codes, never CAPTCHA/robot bypass, never auto-submit; worker first, AI
backup; Mac+Windows parity; candidate data never in the repo; beautify
the UI, never redesign it; original `hamxa9696/visaly` untouched. One bit
at a time, each its own commit with tests and a plain-words report.

## Bit 11 — Live proof harness + live-test pack — IN PROGRESS

**Problem.** Every claim so far rests on simulations. Real ATS pages,
real logins and a real 8 GB Mac may disagree, and without measurement
that disagreement stays anecdote.

**Build.** A structure-only live-proof scorecard (`src/ja/liveproof.py`,
migration 0015): per run, ATS/host (never a URL), fields found/filled/
parked/candidate-corrected, required unaccounted, elapsed time, stalls,
bit exercised, truthful outcome (filled-check / left-for-you / route-stop
/ expired / error), and one failure category from a fixed taxonomy
(login, consent, overlay, discovery, driver, understanding, validation,
review, vision, slow, other — plain definitions in code and docs).
Counts derive from the fill session, ledger, step graph and field events;
the candidate adds only corrections and the failure category. No answers,
values, prose, notes or token-bearing URLs can enter, be stored, or be
exported; the markdown export is scrub-checked and poisoned rows redact.
Failure-to-fixture capture: an anonymised structure snapshot (control
shapes/kinds, employer wording genericised to safe question kinds or
"Question N", options genericised except Yes/No, wording at most a hash,
sensitive labels shapeless, password/robot controls dropped, candidate
values never read) plus a converter to a zoo fixture skeleton (HTML +
manifest entry draft, fictional answers, kit-behaviour TODO). A live-test
pack (`docs/LIVE-PROOF.md`): exact safe Mac steps — backup, side-by-side
test copy on its own port with copied data (existing install and real
data untouched; installer second-copy rule respected), preflight,
choosing five forms (login-gated, Workday/multi-step, dropdown-heavy,
cookie-wall, simple Greenhouse/Lever), never submit during proof,
recording/exporting, exactly what to send back, rollback, Windows parity,
and the later switch-for-real with its database-format warning.

**Status: IN PROGRESS — harness and pack built; live runs pending on the
user's Mac.** This bit is not done until the scorecard evidence from
real forms is back. That evidence is also Bit 12's work list; Bit 12
does not start before it.

## Bit 12 — Real ATS hardening from live evidence

Fix what Bit 11 actually measured, in failure-category order of
frequency/severity: each live failure becomes a zoo fixture from its
snapshot first (red), then a general behaviour fix (never host-specific
hacks), then the fixture joins the gate (green). Re-run the affected
live form type to confirm. No speculative hardening without evidence.

## Bit 13 — Unreadable remainder: guided mode + wrong-account — DONE

For what still cannot be read or operated (closed shadow, cross-origin,
canvas, drawn controls vision cannot settle): a guided mode that walks
the candidate through exactly those boxes in place — highlight, plain
question, their answer typed by them or dictated to the bank — without
losing the rest of the fill. Wrong-account detection hardened: recognise
"signed in as someone else" reliably, park truthfully, resume on the
right account; never sign anyone out or type credentials.

**Built (2026-12-16).** `src/ja/guided.py`: assistable queue (unreadable
remainder only, required first; signature/payment/bank/password/robot
never guided), plain instructions with position words, structure
fingerprint (shape only, hashed), verify-from-fresh-ledger with
wrong-box mismatch re-parking. Ledger parked items carry
identity/rect/kit/assistable; an `assisted` outcome dispositions
filled-and-marked-assisted. Collector: nearby parent-page label for
closed components/frames, payment-like frames parked sensitive with no
assist. Card: "Show me the box Visaly cannot read", outline highlight
(reduced-motion respected), I've-filled-it/Skip/Stop, five-minute
timeout leaves the box parked; verified boxes leave Bit 9 fingerprints.
Walker parks with the guided queue in its trace. Wrong-account:
page-shown identity hints compared locally against the candidate's
profile name/email, observed identity never stored/echoed/sent; strong
mismatch parks asking with confirm (shared/family account remembered
per host as a never-shared structure trait), weak signals (initials,
common first name, own name at another domain) never block, no hint or
SSO chooser means no claim; helper and walker both check. Zoo fixture
`kit-guided` (closed component + sandboxed other-origin frame) joins
the gate. Bits 11/12 remain pending live evidence, not faked.

## Bit 14 — Non-web forms — DONE

The same worker/accounting/truth rules beyond web pages: PDF AcroForm
fields, DOCX form fields/tables, Google Forms, Microsoft Forms, Typeform,
and email-apply (compose the application email with documents attached,
candidate presses send). Each shape gets zoo-style fixtures; anything
unreadable parks with a reason, never a silent skip.

**Built (2026-12-16).** `src/ja/docforms.py`: PDF AcroForm (text,
multiline, comb, checkbox, radio groups, single/multi choice, date and
salary formatting, duplicate labels) filled into a clearly named copy
in the candidate's data folder, every value read back from the written
copy before it counts as filled, original untouched, nothing submitted;
encrypted PDFs park (no passwords handled), scanned/image-only PDFs
park as needing the candidate's eyes (no OCR download justified).
DOCX form tables, `{{placeholder}}`/`[placeholder]` tokens and Word
content controls filled in a copy with formatting kept reasonably.
Google Forms (sections, div-drawn radios), Typeform (one question at a
time, OK/Enter advance) and Microsoft Forms (branching, rating buttons)
join the zoo gate; login walls remain Bit 1 sessions. Apply-by-email:
posting questions parsed, answered under the candidate's words, CV/cover
attached, written as a draft `.eml` that is never sent. Every field is
dispositioned through the Bit 2 ledger; sensitive, legal, declaration,
consent and signature fields always park — Visaly never signs or
declares. Worker first, AI backup, via the same screening resolution;
CLI `ja forms document` / `ja forms email-draft`. No new dependency
(pypdf/python-docx were already the optional render extra). Proof:
`tests/test_docforms.py` plus the three service zoo fixtures. Bits
11/12 remain pending live evidence.

## Bit 15 — Adjacent steps: scheduling, references, onboarding — DONE

What surrounds the application: interview scheduling links (candidate
picks the time; Visaly prepares and records), reference requests
(candidate approves who is asked and the exact words), onboarding forms
after an offer. Assessments are parked for the candidate, always —
Visaly never sits a test, writes assessment answers, or impersonates
the candidate's ability.

**Built (2026-12-16).** `src/ja/adjacent.py`: page/field classification
(assessment wins over onboarding), one park gate inside
`screening.resolve` and `docforms` before bank/rules/AI. Scheduling:
candidate availability rules in their data folder only, slots ranked
with employer and candidate zones shown explicitly (no-zone refused,
taken/blackout/minimum-notice/outside-window refused with reasons,
DST-correct), proposals book nothing, exact-slot confirmation is
recorded and the employer's button stays the candidate's press, no
calendar read and clashes never pretended away. References: referee
supplied by the candidate, never invented or themselves, consent
confirmed before a draft in the candidate's exact words, never sent
or contacted. Onboarding: profile fields prepared, bank/tax/identity,
right-to-work declarations, signatures and uploads park and are never
banked/learned/shared; offer signatures park. Assessments (aptitude,
coding, personality, video) park untouched. CLI `ja forms adjacent
availability|propose-slots|confirm-slot|reference|classify|
onboarding-plan`; four zoo fixtures join the gate. Bits 11/12 remain
pending live evidence.

## Bit 16 — Embedding + active learning, measured — DONE

Decision on evidence: no model download. A new held-out bench written
before implementation scored the Bit 4 matcher 13/35 classify-only with
wrong fills; a deterministic taxonomy-concept semantic layer inside the
same TF-IDF matcher (same thresholds/traps, optional external scorer seam
behind `register_scorer`, absence supported) reached 29/34 classify-only
and 30/34 worker, zero wrong and zero trap fills, ~1.3 ms/label, zero
install cost. Model2Vec/fastembed remain unjustified unless live-proof
understanding failures say otherwise. Active learning: a parked wording
with a weak-but-unambiguous safe reading becomes a candidate-confirmed
structure lesson (hash only, never exported, undoable) when the candidate
answers it inline; sensitive/consent/other-person wordings teach nothing.
Bench: 2 of 5 remaining misses propose correctly, none wrongly.

## Bit 17 — Vision quality / local model — DONE

Benchmark before belief: `src/ja/visionbench.py` + `ja forms vision-bench`
score 32 labelled drawn-control cases (choice/rating/slider/toggle/text/
dropdown, light/dark, small/large) through the real guardrails. Stub
proposers prove the guardrails deterministically (perfect 32/32 hits,
offset 32/32, hallucinated-extra and duplicate-point 0 unsafe,
wrong-label parks 32/32; centre-pull/swapped geometry is measured as
unsafe, not hidden). `--writer` / `--local` render the cases and score a
real proposer on the candidate's computer; unsafe must be zero.
Hardening from perturbation failures: per-kind confidence floors
(text/slider 0.85, toggle/dropdown 0.8, choice/rating 0.75), confidence
must be a real share, crop-edge points and too-close choices park,
wrong-question labels park, rating choices ordered left-to-right,
jumbled slider scales park, dropdown opening click needs 0.88,
learned clicks outside their box refused, crop top-pad scaled/capped
for privacy, and a confirmation look after a choice click (right choice
visibly selected, or park and never learn). Local-model evaluation in
`docs/VISION-LOCAL.md`: Moondream2/SmolVLM2/Qwen2.5-VL-3B (research
licence — ruled out)/OmniParser weighed on size, licence, 8 GB fit;
decision is no bundled/mandatory download, writer stays primary, plus an
optional localhost-only Ollama proposer (`VISALY_LOCAL_VISION_MODEL`,
candidate's own model, graceful absence) used only without writer
vision. Also fixed a pre-existing `guided` name shadow in forms.py that
broke the walker when boxes parked. Signature/robot/sign-in/sensitive
controls remain never touched. Real model quality remains to be measured
on the candidate's writer/machine and live forms (Bits 11/12).

## Bit 18 — Pre-submit trust check — DONE

One final, candidate-facing check before they press Submit anywhere:
every required box filled or explicitly left, review page agrees with
answers, CV attached is the right version, AI-written answers marked,
nothing stale after edits, no duplicate application. A short truthful
summary in Bit 10's language — the last gate is information, never an
auto-submit.

**Built (2026-12-16).** `src/ja/trustcheck.py`: every answer listed with
provenance (candidate / rule / learned / AI / best-guess / assisted, and
"source not recorded" honestly where none was kept); best guesses warned
explicitly on desk, card and export. Review sweep snapshots answer hashes
in the fill session, so answers edited afterwards (candidate inline,
worker refill, AI) flag changed-since-review and block "ready" until
re-swept; re-reporting the old sweep never clears it. The ready verdict
gates through Bit 10's status model itself (`status.derive(trust=...)`),
so card/desk/panel/digest share one wording: required
parked/unaccounted/uninspectable, stale step, review mismatch, missing
CV, unresolved validation and declaration problems block ready.
Duplicate warning: exact/fuzzy employer+role and same-host history,
declined/dismissed respected as set-aside, same-host-different-role no
false alarm, warning only. Attachments show name/version/date; missing
blocks, mismatched warns. Sensitive answers (diversity, legal, work
authorisation, salary, convictions, other-person) flagged "check this"
without re-banking. Declaration/consent ticks are candidate-only: the
helper reports who ticked each (candidate, candidate's accept-privacy
setting, or unknown); a tick with no candidate action blocks ready
prominently. One-tap edit reuses the guarded inline path and updates the
check; a markdown export the candidate keeps carries provenance and
warnings and never a password or code. Desk UI beautified within the
existing identity (hairlines, grouped collapse with true counts,
aria-live once per verdict change, keyboard focus, reduced motion kept);
web bundle rebuilt. Proof: `tests/test_trustcheck.py` (17 tests); full
suite 914 ran / 1 pre-existing error / 171 skipped (baseline 897/1/171);
bench + zoo render gate passed (31 zoo fixtures). Limits: snapshot hashes
prepared answers (page-transformed values are the review sweep's job);
declaration attribution is helper-observed; duplicate history is what
Visaly knows. **Bits 11/12 remain PENDING live proof** — harness built,
live runs on the user's Mac still owed; not done, not faked.

## Bits 11–18 status

| Bit | What | Status | Commit |
|---|---|---|---|
| 11 | Live proof harness + live-test pack | **PENDING live proof** (harness built; runs owed on user's Mac) | `f4e5943d1155` |
| 12 | Real ATS hardening from live evidence | **PENDING** Bit 11 evidence | — |
| 13 | Guided mode + wrong-account | Done | `f29c99f1d3e4` |
| 14 | Non-web forms | Done | `b4e1fa7d5a6e` |
| 15 | Scheduling, references, onboarding | Done | `fbae34a0eb24` |
| 16 | Embedding + active learning, measured | Done | `10e95407ded4` |
| 17 | Vision quality / local model | Done | `0832450386a8` |
| 18 | Pre-submit trust check | Done | this commit |


---

## Upstream sync — 2026-12-17 (visaly `086fca6e`)

Original `hamxa9696/visaly` moved three commits past the last sync
`48b74a1f`. All three were read diff-by-diff and adopted, adapted to the
Bits 1–18 architecture and guardrails; nothing was skipped, and no Bit
behaviour was overwritten:

| Upstream | Adopted as |
|---|---|
| `322f89d0` upload names within 60 characters; every upload in the helper's log | Upload file names capped at 60 characters (title shortened/dropped first, then company) so strict job sites stop refusing them silently; helper traces every upload decision and the asks-for-a-CV-but-no-file-box case |
| `01e65137` a closed job is declined, not tried again; later pages only on the employer's own site; phone codes | Broader closed-job wording in helper + walker, guarded so a notice beside a real form never declines a live application; a closed job is declined (expired, undoable, sent jobs protected) and never retried; later-page following restricted to the employer's form site, never the job board it came from; "Country Phone Code" answered from the candidate's own number, shared codes (+1) resolved by where they live |
| `086fca6e` batches for one country, or one part of it such as Scotland | Batch country filter in API + UI, with GB regions (Scotland/Wales/Northern Ireland) recognised from the job location |

Synced to upstream main `086fca6ed611e44d730b093afc234c22227b8b8f`.

## Bits 19–24 — Browser-worker anti-block series (approved 2026-12-17)

Browser-worker only, in proper bits. Boundary throughout: explicit
blocks and robot checks are respected and parked for the candidate;
the work reduces false-positive blocks, never evades a check.

| Bit | What | Status |
|---|---|---|
| 19 | Helper-first routing, pacing/queue discipline, session/profile hygiene | Done (this commit) |
| 20 | Block taxonomy + per-host memory, official-route preference | Done (this commit) |
| 21 | Human-shaped interaction, network resilience | Done (this commit) |
| 22 | Helper survival: SPA route changes, tab crash, page replaced | Done (this commit) |
| 23 | Self-healing selectors with rollback | Done (this commit) |
| 24 | Downloads/print, clipboard and autofill conflicts | Done (this commit) |

### Bit 19 — DONE

`src/ja/workerroute.py`: helper-first routing when the candidate's
browser has checked in recently, walker as recorded fallback, a host
that blocked the walker (non-shareable `walker_blocked` structure
trait + robot-check memory) helper-only thereafter with no override
back. Per-host pacing: one form in flight per host, 90-second default
minimum spacing, exponential backoff after warning/block; autopilot
queue orders due/longest-idle hosts first and skips pacing hosts.
Walker always uses the persistent per-portal profile with the
candidate's locale/timezone; storage never cleared. Candidate
override and plain-words status via `policy.json` `worker` and the
autopilot status summary. Proof: `tests/test_workerroute.py` (11
clock-injected tests). Bits 11/12 remain pending live proof, which is
also where block rate gets measured.

### Bit 20 — DONE

`src/ja/blocks.py`: block taxonomy (firewall, robot check, account
restricted, geo — hard, parked/helper-only; rate limit with
Retry-After honoured, slow-down, empty form, redirect loop, login
loop — soft, longer spacing / official route / park), per-host memory
in the candidate's folder (host/kind/counts/timestamps only),
exponential spacing on repeats, soft escalation to helper-only,
decay after success and time, plain-words candidate wording, helper
mirror in `fill.js` (`block_kind`), walker error classification, and
official-route preference: a known-ATS link switches only when
employer and title both match the posting, candidate told why.
Proof: `tests/test_blocks.py` (16 tests). Bits 11/12 remain pending
live proof, where block rate gets measured.

### Bit 21 — DONE

`src/ja/interact.py`: scroll-into-view + hover/focus before walker
clicks and typing, short answers typed at a plausible cadence (quick
fields stay quick), long answers set paste-like, event-driven settle
unchanged; helper only scrolls into view before writing. Navigation
retries transient failures bounded with backoff, 429/503 stops and
honours Retry-After via Bit 20 spacing, DNS/TLS park plain without
retry, dropped connection parks with the session kept for resume.
Sequential walker and browser caching unchanged. No fingerprint
spoofing, CAPTCHA evasion or proxy rotation. Proof:
`tests/test_interact.py` plus bench/zoo timing and correctness.
Bits 11/12 remain pending live proof, where block rate is measured.

### Bit 22 — DONE

Helper survival: the loader injects on SPA route changes as well as
full loads; the agent is one per page (duplicate injection wakes it,
single-flight), watches popstate/hashchange/pageshow (back/forward
cache), visibility and iframe navigation, retries a silent Visaly
with bounded backoff and re-sends a lost fill report instead of
refilling. The fill watcher survives replaced boxes and a replaced
body (card restored), refills redrawn boxes with the candidate's own
edited words first, never over a kept edit or a deliberate clear;
candidate edits are kept with the application at once so a crash or
reload refills their words. Durable sessions in flight, parked or
done are offered again on reload; the owning tab reclaims its claim
immediately, a duplicate tab is refused while the lease lives, and
another tab's heartbeat never extends it. Disconnect heartbeats say
plainly when Visaly stops answering (never green) and restore the
card on reconnect. Watches are bounded and clean up observers,
listeners and timers. Proof: `tests/test_helper_survival.py` plus
real-Chromium SPA/replaced-body/reload/duplicate-injection/iframe
fixtures in `tests/test_filler.py`, bench/zoo gate. Bits 11/12 remain
pending live proof.

### Bit 23 — DONE

`src/ja/heal.py` + helper mirror in `fill.js`: recipes carry identity
(label/role/type/kind/section/neighbours) and node descriptors; when a
redesign changes the kit, the control is re-found by identity
(confidence ≥0.78, margin ≥0.08), steps remapped onto the new nodes,
run only when unambiguous, verified by the existing read-back.
Duplicate/weak/lost park with plain words; sensitive, payment,
signature, declaration, credential and upload boxes never heal. A
verified heal writes a new recipe version under the new kit with the
previous version in history and the old entry superseded; a healed
version failing before proving itself rolls back to the previous
version, quarantined. Proof: `tests/test_heal.py` redesign benchmark
3/3 healable repaired, zero false heals, 7 park cases parked right.
Bits 11/12 remain pending live proof.

### Bit 24 — DONE

`src/ja/downloads.py` + walker/helper/trust-check wiring: confirmation,
offer and application-copy downloads captured into the candidate's
`documents/` under safe names — known document types only, 25 MB cap,
magic-byte check, owner-only, never overwriting, never executed;
executables/archives/unknown types refused and parked plainly, failures
park without changing the outcome. Print-to-PDF review/confirmation copy
where the browser allows. A paste is a candidate edit, remembered and
never overwritten; Visaly never writes the clipboard (copy summary is
the candidate's own action, no secrets). Values already in a box keep
unknown `browser-autofill` provenance, win conflicts, and are flagged by
the trust check. Password-manager/autofill overlays are never touched.
Proof: `tests/test_downloads.py` (14 tests incl. real-Chromium
download/print capture), bench/zoo gate.

**Browser series 19–24 complete:** helper-first routing/pacing/profile
hygiene (19), block taxonomy/per-host memory/official route (20),
natural interaction/network resilience (21), helper survival (22),
self-healing selectors (23), downloads/print/clipboard/autofill (24).
Bits 11/12 remain PENDING live proof on the candidate's machine, which
is also where block rate and live confirmation pages get measured.

## Upstream sync — 2026-12-17 (visaly `c39693a7`)

Original `hamxa9696/visaly` moved one commit past the last sync
`086fca6e`. It was read diff-by-diff and adopted, adapted to the
Bits 1–24 architecture; nothing was skipped, and no Bit behaviour was
overwritten:

| Upstream | Adopted as |
|---|---|
| `c39693a7` the numbers agree: receipts are not interview calls, days are the candidate's own | A receipt that only describes the interview/recruitment process or offers adjustments/accommodation (or names an interviews@ address) is a receipt, not an invitation; receipts earlier misread as interview calls are put right with each Mail-app inbox check (message found by id in whichever account holds it, each message re-read once, a later rejection/offer/assessment stays); "today"/"this week" and model calls today count by this computer's clock, not UTC; the Sent page says how its numbers add up (sent in all = waiting or answered + turned down) |

Synced to upstream main `c39693a7b108a044f937f4e9e2b34eb2c6a9a758`.

## Bits 25–29 — approved 2026-12-17 (Japanese/RTL excluded by the user)

25. Real accessibility-tree inventory via CDP (fourth ledger witness).
26. Chaos/soak testing.
27. Security/dependency audit and fixes.
28. Release/rollback safety.
29. Browser extension packaging.

### Bit 25 — DONE

`src/ja/cdp_a11y.py`: the automatic walker collects Chromium's real
accessibility tree (`Accessibility.getFullAXTree`) as a fourth ledger
witness, reconciled by `ja.ledger` exactly like DOM / in-page
accessibility / tab. Nodes merge with in-page entries by the collector's
ledger stamp (groups/composites still count once); a control only CDP
sees — e.g. a zero-height aria textbox the in-page witnesses miss —
parks as a disagreement, never a silent skip. Ignored/hidden nodes are
not witnessed; duplicate names stay separate; canvas signature/drawn
boxes park as before. Privacy: AX values are read for presence only and
never retained; DOM attributes are identity-only. Graceful absence:
the candidate-browser helper has no CDP and is unchanged, and any CDP
failure returns the step to the three in-page witnesses. Measured on
the fixture: 8 entries in about 16 ms. Proof: `tests/test_cdp_ledger.py`
(mock AX tree + real Chromium), bench/zoo gate. Bits 11/12 remain
PENDING live proof.

### Bit 26 — DONE

`src/ja/chaos.py` (`ja forms chaos --soak 50 [--out report.md]`):
deterministic chaos scenarios on throwaway folders with a fictional
candidate — browser killed mid-fill (lease freed, answers intact, new
tab claims), 20 duplicate resume triggers (exactly one claim), app
restart mid-session, network drop (bounded retry then plain park),
hanging AI (only its questions park), database locked (WAL readers
unblocked), corrupt database copy (no crash, no overwrite), disk full
on save, and 30 expired sessions reaped. One failure exposed and
fixed: a disk-full download save raised a raw OS error and left a
`.part` file; it now parks in plain words and cleans up
(`downloads.save`). Soak: 50 forms back-to-back in about 0.42s
(8.4 ms/form), peak memory about 46 MB in this environment, all 50
done. Longer soak on the candidate's computer:
`ja forms chaos --soak 500`. Proof: `tests/test_chaos.py`, bench/zoo
gate. Bits 11/12 remain PENDING live proof; next Bit 27.

### Bit 27 — DONE

Security/dependency audit and fixes (`docs/SECURITY.md`): plain Claude
calls now run with no tools/MCP/session (prompts carry untrusted posting
text); dashboard API requires a custom header (CSRF defence incl.
no-Origin requests), refuses cross-site fetches, caps bodies at 32 MB and
sends CSP/nosniff/frame-denial headers; the helper loader relays only
allowlisted filler paths from its own contexts; posting-link fetches go
through `ja.netguard` (public https only, resolved-address check, redirect
re-check, size caps) and platform ids are validated; `OLLAMA_HOST` is
localhost-only everywhere; feed DTD/entity refusal covers the whole
payload and spreadsheet/DOCX/PDF parsing caps expansion, members, pages
and text; library/document paths resolve symlinks and stay inside,
letter/reveal ids validated; uploads validate base64 and magic bytes;
writer error text is redacted; helper token modes tightened on read;
dependency floors raised with major caps, CI least-privilege,
Dependabot weekly. Residual risks documented in `docs/SECURITY.md`
(local-process API access by design, DNS-rebinding TOCTOU bounded by
credential-free capped reads, installer integrity is Bit 28). Proof:
`tests/test_security.py` (14 tests), bench/zoo gate. Bits 11/12 remain
PENDING live proof; next Bit 28.

### Bit 28 — DONE

Release/rollback safety (`src/ja/release.py`, `docs/RELEASE.md`):
a verified, owner-only, checksummed backup is taken before every
schema migration and a failed backup refuses the upgrade;
migrations remain one atomic transaction (interruption rolls back,
backup is the second way back; newest five kept). Health gate in
`visaly` start and `ja release health` refuses a broken start in
plain words (data newer than code, corrupt database, missing
files); older code never opens newer data. `ja release
backups|restore` verifies checksum/integrity, keeps the current
database as a pre-restore copy, refuses newer-format backups —
safe downgrade path documented. `ja release manifest|verify`
SHA-256 release checksums, generated and verified in CI;
integrity against corruption, explicitly not publisher signing
(no key infrastructure; PyPI hash lockfile remains future work,
SECURITY.md residual updated). Proof: `tests/test_release.py`
(8 tests: backup-before-migration, backup-failure refusal,
interrupted-migration rollback, newer-data/corruption health
refusal, tampered-backup refusal, manifest/verify, pruning),
bench/zoo gate. Bits 11/12 remain PENDING live proof; next Bit 29
browser extension packaging.

### Bit 29 — DONE

Browser extension packaging (`extension/`): Chrome MV3 package of the
same helper, for the candidate's own Chrome instead of only Visaly's test
browser. Service worker relays only allowlisted filler paths to
`127.0.0.1` (paired port + code via `ja forms extension-pairing`) and
injects fill.js/agent.js copied from `src/ja/web/` by
`extension/build.py` with a hash stamp — tests fail on drift. Minimal
permissions (`activeTab`, `scripting`, `storage`, `sidePanel`; standing
host access localhost only; employer sites and `tabs` optional grants),
no content scripts, no remote code, CSP `script-src 'self'`, popup
status, options pairing/site-access, side panel reused, generated icon
mark (not a redrawn logo). Server accepts the `extension` home under the
pairing token. Unpacked install, Web Store checklist and Firefox/Safari
notes in `extension/README.md`. Proof: `tests/test_extension.py`
(manifest/permission audit, localhost-only relay, bundle freshness, zip,
real-Chromium unpacked load + popup). Not yet Web Store published.

**Bits 25–29 series complete** (CDP accessibility witness, chaos/soak,
security audit, release/rollback, extension packaging; Japanese/RTL
excluded by the user). Bits 11/12 remain PENDING live proof on the
candidate's machine — now including filling from their own Chrome via
the extension.

### Bit 30 — DONE

Extension robustness + employer-site permission granted flow (user
2026-12-17: employer-site permission should be granted; make the
extension robust). First install opens Options onboarding — Step 1
pair, Step 2 the **recommended** one-click grant of `https://*/*` +
`tabs` so forms fill as they load in the candidate's own Chrome.
Chrome requires the candidate to grant optional access; the UI/docs
say plainly no extension can grant it silently, and the manifest
keeps standing host access at `http://127.0.0.1/*` only (audit test).
`extension/core.js` holds the shared permission state machine
(not-asked / granted / partial-https / partial-tabs / declined /
revoked, history in `storage.local`), truthful server states
(unpaired / answering / down / wrong-code), bounded retry/reconnect
timing, plain injection-failure words and local-log rules; popup and
options both show permission state, granting injects into already-open
forms (all windows), revoking stops auto-fill at once, declining keeps
the activeTab "Fill this tab" fallback. Robustness: pairing/onboarding
persist across service-worker/browser restarts and extension updates
(update re-injects open granted forms, never reopens onboarding);
injection retries bounded (400 ms/1.2 s/3 s) for navigation/SPA/frame
replacement with a duplicate-injection guard (serialised session
record — a concurrent-injection clobber was caught by the harness and
fixed); CSP/restricted failures said plainly, never silent; localhost
down schedules bounded reconnect (no `alarms` permission taken);
`ja forms extension-pairing --rotate` kills the old pairing code
server-side for re-pair; claims per-tab across windows; error log
local-only, capped at 100, query strings/credential-shaped text/app
ids redacted, no answers, no telemetry. Wrapper assessment written in
`extension/README.md`: stay with localhost web app + extension
(Tauri/Electron/PWA trade-offs tabled for 8 GB machines); no wrapper
built. Proof: `tests/test_extension.py` (+4 tests: no-broad-standing
audit, onboarding wording/state visibility, rotation kills old code,
Node harness) and `tests/extension_harness.js` (39 checks: every
permission state, install/decline/grant/partial/revoke, duplicate
guard, retry-then-ok, CSP plain failure, server down/up/wrong-code,
rotation re-pair unlogged, worker restart + update resume, relay
guards), real-Chromium unpacked load with popup/options permission
state. Suite 1041 ran / 1 pre-existing error
(`test_web_batch_writes` child-pipe) / 180 skipped (baseline
1037/1/180). Bench 45/45. Zoo: 30/31 fixtures fully held;
`kit-native` 4/6 in this environment (pre-filled wrong Email/Current
employer not corrected) — deterministic on isolated re-runs and
unrelated to this bit (no fill/agent/zoo code touched; handoff diff
is the rotation addition only), recorded honestly rather than hidden;
worth its own investigation. Bits 11/12 remain PENDING live proof on
the candidate's Mac — including the real Chrome grant prompt, which
only the candidate can click.

**`kit-native` prefill fix — DONE (user-requested, 2026-12-17).** Root
cause: Bit 24's "already holds words" guard treated a page's own
pre-fill exactly like the candidate's paste/autofill, so stale portal
values beat the planned answer. Fix, both fill paths: source and
timing decide — candidate paste/typing (trusted events) and values
appearing after Visaly first saw the box keep their words and are
flagged; a differing value present at first encounter is page pre-fill
and the planned answer corrects it; written drafts keep the
protection. `kit-native` back to 6/6; regression tests in
`tests/test_downloads.py` (first-encounter correction, later-appearing
kept+flagged, draft kept).

### Bits 31–34 — user-approved 2026-12-17

31 agent-led setup, 32 Mac/Windows setup parity, 33 form database for
every user, 34 minimal-question inference onboarding. The former Bit 31
Tauri wrapper candidate is **deferred/renumbered**: only if Bits 11/12
live proof shows install/update friction is the measured blocker, per the
Bit 30 wrapper assessment in `extension/README.md`.

### Bit 31 — DONE

Agent-led setup: `docs/SETUP-FOR-AGENTS.md` instructs Claude Code/Codex
to do every technical step themselves — detect the computer, install,
pair the extension, verify — asking the person only to click Yes/Allow,
sign in themselves, or copy ready-made words back. Permission pop-ups are
announced in one plain sentence before they appear; refusals are respected
with fallbacks, never worked around. `src/ja/setupguide.py` is the shared
plain-words state machine (7 steps, resume, failure prompts;
`ja setup-guide status|prompt|done|undo`, works before any candidate
exists; `/api/setup/guide`). The app's set-up page shows one visual
picture-card at a time — diagram, at most three short lines, permission
warning, copy-help-words button, mark-done — and the extension Options
page gained the same copy-help-words button. AGENTS.md/README/INSTALL
point agents at the guide first. Proof: `tests/test_setupguide.py`
(state/resume, plain-words/no-technical-terms, visuals/prompts, failure
prompt, docs/UI presence), web bundle rebuilt. Bits 11/12 remain PENDING
live proof; next Bit 32 Mac/Windows setup parity.

### Bit 32 — DONE

Mac/Windows setup parity: same 7 plain-words steps in each computer's own
words — Mac helper-tools/Install-or-Yes pop-up and home folder, Windows
Yes/blue-box More-info-Run-anyway pop-up and desktop shortcut — via
`setupguide.SYSTEM_WORDS`; failure help-words name the computer. Chrome
detection fixed to look where each system really installs it
(/Applications on Mac, Program Files/%LOCALAPPDATA% on Windows) instead of
PATH only. Simple mirrored docs `docs/SETUP-MAC.md` and
`docs/SETUP-WINDOWS.md` (same headings, pop-ups, extension Allow, final
check, troubleshooting copy-words), linked from INSTALL. CI matrix
(windows-latest + macos-latest) now also runs the real installer on each
(install.ps1 -Writer none -NoStart / install.sh), not only pip. Parity
checklist tests in `tests/test_setup_parity.py` (same steps, own words,
Chrome places, mirrored docs, installer/CI coverage). Bits 11/12 remain
PENDING live proof; next Bit 33 form database for every user.

### Bit 33 — DONE

Form database for every user: `src/ja/form_database.json` (database v1,
103 structure entries: 52 prototype, 27 catalogue, 18 zoo question
wordings as hashes to safe kinds, 6 canonical kit drivers) generated
reproducibly by `scripts/build_form_database.py` from the taxonomy,
question catalogue and form zoo — structure only, no answers or personal
data, checksum-verified. The same file ships in the package on Mac and
Windows (package data, covered by the release checksum manifest) and
imports on first run and whenever a release ships a newer database
version (`ja.formdb.ensure_current`, wired into first run and app start;
`ja forms form-database status|update|opt-out|opt-in`). Entries land as
`bundled` provenance (migration 0017): lower confidence, decay and
first-failure quarantine like imported knowledge, never re-exported, and
the candidate's own/candidate-confirmed/imported learning always stands
over them. Opting out deletes the bundled lessons and stops re-import;
opting back in restores them. Updating the database = bump
`formdb.DATABASE_VERSION`, regenerate, ship in a release; every install
imports the newer version on next start. Proof: `tests/test_formdb.py`
(valid/scrubbed pack, reproducible seed, first-run import + idempotence,
own wins, opt-out/opt-in, tampered/poisoned refusal, never exported,
quarantine, version update, same file both systems). Bits 11/12 remain
PENDING live proof; next Bit 34 minimal-question inference onboarding.

### Bit 34 — DONE

Minimal-question safe inference onboarding: `src/ja/infer.py` takes only
facts the candidate stated (citizenships, residence, permits with expiry,
"no visa or work permit anywhere else", optional gender/religion,
per-country driving licences, target countries) and works out the rest —
nationality, a per-country work-authorisation/sponsorship matrix, and the
no-permits default (outside citizenship countries, sponsorship is needed).
Every inference carries plain-words reasoning, confidence and provenance
`inferred` through screening and the pre-submit trust check. Sensitive,
legal and diversity inferences (nationality, work authorisation, gender,
religion) need one-tap confirmation before first use; unconfirmed they park
or fall back to "prefer not to say". Nothing is inferred from a name or
photo; ethnicity, disability, veteran status, convictions and similar are
asked grouped with "prefer not to say", never inferred; driving licences
are asked per relevant country and never carried across borders; permit
expiry is asked so an expired permit is never claimed. Contradictions
(living somewhere with no citizenship, permit or visa) block use until
corrected. Correcting a stated fact recomputes dependents and retracts
confirmations whose value or reasoning changed; a candidate override wins
permanently. Surfaces: simple cards on the set-up page (facts, worked-out
answers with reasons, confirm buttons, questions left), `/api/setup/inference`
endpoints, and `ja infer status|record|confirm|override`. Proof:
`tests/test_infer.py` (the user's example end to end, screening + trust
check marked inferred, unconfirmed sensitive, contradiction + correction
cascade, permit expiry, override). Bits 11/12 remain PENDING live proof.

**Four-bit summary (31–34):** agent-led setup with permission pop-ups and
visual plain-words steps (31), Mac/Windows setup parity (32), form
database bundled for every user (33), minimal-question inference
onboarding (34). All done; Bits 11/12 live proof remains the only gate.

### Bit 35 — DONE

Onboarding-confusion fix from live screenshot: welcome overview first,
system-run quick tests (`src/ja/setupchecks.py`, `/api/setup/checks`) derive
every step Done / Needs you / Waiting with proof — OS/Python/Chrome,
Claude Code/Codex CLI answered + sign-in linked test, app answering,
extension installed/paired/permission (paired hello records time/build/
permission only), form database, profile completeness. No manual
"This step is done" tick. Extension card never disappears before a profile
exists (root cause: status endpoint required a candidate folder).
Completed steps collapse with "Done — see the proof"; one clear next
action; copy-help secondary; checks auto-run and re-run. Animation uses
the already-bundled Motion library (motion/react, existing dependency,
MIT) customised to Visaly teal/blue: welcome orbs, staggered steps,
spring progress, drawn check, status pulse; prefers-reduced-motion off.
Screenshot fixture verified. Bits 11/12 remain PENDING live proof.

### Bit 36 — DONE

Dedicated screens for set-up and onboarding (user direction: one page
does not deliver the better experience). Welcome map first — every step,
live Done / Needs you / Waiting state, one Start/Continue button — then
one dedicated screen per set-up step (7) with progress stepper header
(Welcome, steps, Summary, Your details; done/current clickable,
aria-current), animated Motion transitions in brand colours, proof on
Done, one primary action on Needs you, Back/Next, auto-advance when a
system check turns the viewed step Done, and a final all-done summary
with step-by-step proof. Your details sections are dedicated wizard
screens too (You/Documents/Goals/Writer/Profile/What Visaly
knows/Sending), saved as you go with plain validation. System-run
checks, extension/CLI proof, keyboard focus to each screen heading and
prefers-reduced-motion preserved. Screenshot fixtures verified.
Bits 11/12 remain PENDING live proof.
