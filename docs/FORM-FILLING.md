# Filling any job application form

Visaly fills job application forms only. Employers use a few dozen hiring platforms and
thousands of their own career sites, so form filling is built in three layers that do not
depend on which site a form is on, plus the AI working ahead so a form fills at once.

## Layer 1: what the form asks (question kinds)

Whatever the wording or language, a job form asks one of about forty kinds of question:
identity (names, email, phone, address), links, the right to work and sponsorship, terms
(salary, notice, start date, relocation, travel), background (years, degree, school,
employers, skills asked as yes/no, languages, licences), motivation (why us, cover letter
text, a time when…), legal (record, previous employment here, conflicts), diversity questions
(always "prefer not to say" unless the candidate chose otherwise), consent and declarations,
documents, and how the candidate heard of the job.

- The kinds live in `src/ja/screening.py` (identity, visa, salary, notice) and
  `skill/standards/question-types.yaml` (the rest); `common-questions.yaml` holds wordings
  answered for every new candidate from their documents.
- A wording seen once is kept with its answer (the answer bank), so it is never asked again.
- **A field's name** is read in the order screen readers use (WAI-ARIA accname): its label,
  `aria-labelledby`, `aria-label`, the `title` a pointer shows, then its placeholder; with
  none, the words in its own box (a table row, "City <input>"), which make it a real question
  even when the box carries only a coded name.
- **When the label says nothing** ("Field 3", a code), the field's own markup decides, as
  browsers' autofill does (`src/ja/fieldkind.py`): its `autocomplete` token (`given-name`,
  `email`, `tel`) or its coded name in several languages (`fname`, `vorname`, `achternaam`).
  Only for identity facts, and never over a label a rule can read ("Emergency contact number"
  is not the candidate's phone because the box is a phone box). The approach follows Chromium's
  and Firefox's autofill heuristics; the patterns are Visaly's own.

- **Questions asked in the negative** ("Are you NOT authorised to work…", "Do you not require
  sponsorship?", "Are you unable to…"): a rule answers the plain question and the yes/no
  choice is turned round; a written answer is parked for the candidate ("asked in the
  negative"). **Two questions in one** ("…the UK and do you require sponsorship?", or two
  question marks) are parked unless both parts get the same yes or no from the candidate's
  standing answers (`screening.guard`).
- **Details about someone else**: a name, email, phone or address box whose label names a
  referee, reference, emergency contact, next of kin or a manager to contact, or that sits under
  such a heading (the `section` the helper sends), never gets the candidate's own details or the
  AI's. It is parked ("about another person: only you can give their details"), left empty on
  the page and listed on the card as "Email (Referee)"; what the candidate types there is never
  kept as their own answer (`screening.another_person`, `aboutOther` in `fill.js`).
- **Who wrote each answer**: the resolver's report has a `sources` map per label (`bank`: the
  candidate's own saved answer, `rules`, `model`: the AI, also when the AI's answer was kept in
  the bank). `handoff.more()` returns it with the answers, and keeps it with the application's
  answers, so a form opened later knows which prepared answers the AI wrote (`ai` in its data).

## Layer 2: how the answer is put in (control types)

Forms are built from about fifteen kinds of control, made with a few dozen interface kits
(native HTML, React Select, MUI, Ant Design, Headless UI, Select2, Chosen, Workday's own…):
text and long text, native select, searchable drop-down (type, then pick), search-as-you-type
from the employer's server (city, school), radio buttons and checkboxes (also yes/no shown as
two buttons), dates (native, three selects, calendar pop-up), phone with a country code, file
upload (hidden input behind a button, drop area), rich text, "add another" employer or school,
consent ticks, typed signature, and multi-page forms.

- One driver per control type in `src/ja/web/fill.js`, found by how the control behaves (its
  role, its option list, a file input), never by which site it is on.
- **Typed as a person's keys are:** a text box gets its value through the browser's own
  editing (`execCommand('insertText')`, which sends the input event with the inserted text, as
  testing-library's `user-event` does), then is read back; only when that does not hold is the
  value set the way React reads it. Masks that build the value from each insertion take it.
- **Every field is read back after filling**: its visible value and any error beside it.
  Nothing is reported as done until the page shows it (the Greenhouse upload that showed
  "CV attached" while the page said "Cannot read properties of undefined" is the case this
  stops).
- **Choices are matched without the AI first** (`bestOption` in `fill.js` for radio groups,
  tick-box groups, native selects and lists that open; `option_match` in `forms.py` for the
  automatic walker, which then writes the form's own words). In order: the same words; a
  synonym (yes and "Yes, I do"; UK, United Kingdom, Great Britain, GB; US, USA, United States
  (of America); UAE, United Arab Emirates; "Prefer not to say", "Prefer not to answer",
  "Decline to self-identify", "I don't wish to answer", "Rather not say"); a choice that begins
  with the answer ("Yes" -> "Yes, I will require sponsorship") or that the answer begins with;
  most words in common. A one-word answer other than yes or no is never found inside a longer
  choice ("Male" never becomes "Female"), a choice that says the opposite ("No" and
  "Yes, ..."; "not") is never taken, prompts ("Select...", "-- No answer --") are skipped, and
  a tie goes to the AI, which also gets any answer that matched nothing.
- A list that opens is read until the wanted choice is there (no waiting for the whole list
  to settle); suggestion boxes are looked at every 75 ms and the pick checked in 50 ms steps
  (up to 400 ms); the check for a page that wiped what was written comes 350 ms after a
  step (200 ms for a later question).
- Files go in at once, except where the page prepares its uploads first: on a Greenhouse host,
  or a page that has asked Greenhouse for upload places (`presigned_fields`), the file waits
  until 900 ms after the last of those answers (looked at every 200 ms, at most 15 s).
- **The final check** (end of each step, before the card): every text box, list and date Visaly
  wrote is read again and compared with what it meant to write (letters and digits, a phone's
  last nine digits, the same date, the same number). A value the page wiped or changed is
  written once more; one the page still changes is listed for the candidate ("the page changed
  Visaly's answer") and not counted as filled. Required boxes still empty, and boxes with an
  answer that show the page's own error beside them, are listed too, so the card never says
  "The form is filled in" over them. A box the candidate typed in themselves is left alone.
- **Honeypots** (boxes a person cannot see or reach, set to catch programs) are never filled
  and never listed: a text, email, phone, URL, number or long-text box that is off the screen,
  faded out (opacity 0, `visibility:hidden`), smaller than 2 pixels, or inside a small
  `aria-hidden` box, when nothing visible stands for it (its label, the web component it lives
  in, a control that names it, or a control beside it in its own small box); and any box whose
  name or label says to leave it empty ("honeypot", "do not fill"). Hidden uploads, tick boxes,
  radio buttons and native boxes behind a styled list are never taken for one.
- **Answers the AI wrote** get a thin dashed blue outline and a note on hover, and are listed on
  the card under "Written by the AI: check these before you submit" (a click goes there). The
  candidate's own saved answers and the rules' answers are never marked.
- A control no driver recognises goes to the AI once, with that control's markup and what it
  looks like; the steps that worked are kept by the control's shape (its kit), so the next
  employer using the same kit is filled without the AI.

## Opening the form, and cookie banners

- **The posting's Apply** is found by a control's accessible name (`aria-labelledby`,
  `aria-label`, its words, its value, its `title`). "Apply manually" (where a page offers to
  read the CV instead) comes first; then the start labels known for the posting or its
  platform and labels learned for the site; then other wordings ("Apply for the Data Analyst
  role", "Apply for this job", "Start application", "Begin application",
  "Continue application", "Apply online",
  "Apply here", and the languages of `form-types.yaml`). Each is scored: links to `/apply` or
  a known ATS and buttons in a dialog or the page's main part count up; footers and side panels count down, a sticky header or mobile menu
  counts down less (it may hold the only Apply), links to sign in, share, save or refer further down, and any
  button in a "Similar jobs" or "Recommended" list is never pressed. A button already pressed
  is pressed again only when no other is left. Visaly never presses Submit, Send or Next,
  never a CV-reading or LinkedIn/Indeed autofill, never a robot check or a sign-in.
- **Cookie banners** are declined first, always ("Reject all", "Reject non-essential
  cookies", "Essential cookies only", "Only necessary", "Continue without accepting",
  "Nur notwendige", and the other languages), read by accessible name, also inside open
  shadow roots and same-origin frames. The major consent platforms are recognised by
  their own container fingerprints (OneTrust, CookieBot, UserCentrics, Didomi, TrustArc,
  Sourcepoint, Quantcast, Civic, Osano, Termly, Iubenda, CookieYes, Complianz, Borlabs,
  Axeptio, Tarteaucitron, Klaro, CookieScript, ConsentManager, Funding Choices, Securiti,
  Ketch; `src/ja/gettoform.py`). The detector/method shape follows the approach
  Consent-O-Matic made familiar, but every selector and pattern is Visaly's own, written
  from the platforms' public behaviour: Consent-O-Matic's repository carries no licence
  we could verify, so none of its rules or data are copied. A decline hidden behind
  Manage/Customise is followed through up to three layers, optional toggles that start
  switched on are turned off before "Save/Confirm my choices" is pressed, and
  strictly-necessary toggles are never touched. Accept is never a shortcut: an
  accept-only banner is answered only when it is actually blocking the form (a fixed
  strip across the page, a modal, or a page that will not scroll), after a second look;
  a corner notice that offers no decline is left for the candidate, because consent is
  theirs to give, and the form is filled around it. An "I agree" that is not in a cookie
  banner is never pressed. What was pressed or left, and which platform it was, is
  remembered per host with the site's recipe. A banner that reappears after sign-in or a
  step is answered the same way.
- **Overlays** between the candidate and the form — newsletter and job-alert popups,
  chat widgets, app-install banners, survey/feedback prompts — are dismissed by their
  own close/"No thanks" control only, only inside a container that names itself as one
  of those. A dialog holding a form, a sign-in, a code, consent or a validation message
  is never dismissed.
- **Postings with no form to fill** park with a plain reason instead of hunting for an
  Apply button that is not there: already applied, posting closed, apply-by-email (the
  address is named), age gate, paywall, geo wall. Read from the main posting text, so a
  similar-jobs rail cannot park this job. The park is kept with the Bit 1 session.

## Layer 3: platform recipes

The platforms most jobs use get a recipe on top of the two layers: how to open the form, where
uploads go, their known quirks. They live in `skill/standards/form-types.yaml` and the site
recipes in `src/ja/forms.py`. First ten: Greenhouse, Lever, Ashby, Workable, SmartRecruiters,
Recruitee, Teamtailor, Personio, BambooHR, Workday.

## The AI working ahead

A form should fill the moment it opens, not wait for the AI then.

- **Questions known before the form opens.** Greenhouse publishes every question of a job
  with its choices (`boards-api.greenhouse.io/v1/boards/{board}/jobs/{id}?questions=true`),
  Recruitee its extra questions (`/api/offers/{slug}`); others to check: Ashby, Workable,
  SmartRecruiters, Lever. For an employer's own site, the questions seen there before
  (`form_questions`) stand in.
- These are answered while the CV and letter are written, in one AI call for the batch, and
  saved with the application, so the form fills from them at once.
- At the form, anything still open goes in small batches (never one per question): short
  questions apart from written answers, at most eight short or three written at a time, so
  a slow essay never holds up a yes/no and one batch failing parks only its own questions.
  An open form goes before batch work (see `hosts.calling`).

## When the AI does not answer, or answers badly

The form never depends on one AI call succeeding:

- **Jobs, not long requests.** The helper submits the questions and polls the same job
  (`handoff._job`); asking again rejoins the running job, a collected answer stays
  collectable briefly so a lost reply never re-asks the AI, and a failed job says
  `{"failed": true}` and is forgotten quickly so asking again retries it. The helper
  tolerates lost replies and one failed job before parking; only a helper that never
  answers at all gives up early. At most two of the open form's AI calls run at once, so
  a slow batch of answers does not queue the small button/choice questions behind it.
- **Retry and fallback.** A crashed call is retried once after a short pause, then the
  other writer is asked; a usage limit goes straight to the other writer and is remembered
  for an hour; a timeout is never retried on the same writer (it would burn the same long
  wait again). A writer that fails twice in a row is passed over for three minutes, then
  probed again. For the two picking jobs (which choice fits, which button opens the form)
  the local model is the last fallback, checked by the same validator: it can only pick
  from what Visaly offered.
- **Per-question isolation.** Answers are validated one question at a time. A bad answer
  is named so the model can correct it, but the answers that checked out are kept even if
  every retry still carries a bad one. A writer that times out, crashes or is used up
  parks its batch with a reason; deterministic answers still fill, and the questions are
  asked again next time (not recorded as unknown).
- **Confidence.** A choice, number or date the model itself marks low-confidence is never
  filled silently or banked: it parks for the candidate with the reason said plainly.
  Written answers are kept for review and never banked.
- **Read-back.** Values the page rewrites into something else are written once more; a
  field that still will not hold its answer is listed as left, never counted as filled.
  The automatic sender does the same per control, quick controls first, and parks instead
  of submitting when a required control would not take its answer.

## Learning from each form (`src/ja/formlearn.py`)

**The step-by-step record.** Every form Visaly's browser fills is a row of `form_runs`
(application, site, start, end, outcome: `filled`, `needs_cv`, `signin`, `robot`, `consent`,
`gate`, `blocked`, `unfilled`, then `sent` once the employer confirms). Each question of each
step is a row of `field_events`: its words, a key (a hash of its normalised words and kind),
its kind, the control kit (below) for a box the reader could not read, where the answer came
from (`bank`, `rule`, `standing`, `model`, `candidate`, `learned`, `none`), what happened
(`filled`, `kept`, `left`, `refused`, `changed`), a short reason code for a left box
(`no_answer`, `nomatch`, `unknown`, `unread`, `operator_failed`, `cv_not_attached`...) and the
attempts. No answer, password, code or sensitive answer is stored. fill.js adds the source and
outcome to what it already sends to `/seen`; the server works out bank/rule/standing from the
answer bank. `changed` is sent once when the candidate changes a box Visaly filled (a trusted
change event, not one of Visaly's own writes). `done` ends the run; a CV that did not go in
adds a `cv_not_attached` event.

**The operator.** When `unread()` outlines a required box the reader cannot read, and its
question has an answer (saved, or from the same `/answer` call every other question uses),
fill.js takes a snapshot of up to 40 nodes around it: the box's own field (walked up while no
other visible box is inside), with tag, role, type, aria attributes, a short own text, class
names, parent index, drawn or not, read-only or not. Never a value or a script. It goes to
`/api/filler/operate/{app}` → `handoff.operate()` → AI task `operate_control` (prompt
`skill/prompts/operate_control.md`, `standard` tier), run as a job like `choose`. The AI
answers with at most six steps of `click`, `type` (text must be the literal `ANSWER`),
`select_option` (an option that is `ANSWER` or a visible text inside that node), `toggle`,
`wait_for`, `verify_value`. `formlearn.validate_plan` refuses any other verb, an index outside
the snapshot, invented text, a read-only or hidden box to type in, and any press on a control
that sends, moves on, signs in, uploads or leaves (`NEVER_PRESS`, `forms.AVOID`, submit
buttons, links). For a sensitive question (right to work, sponsorship, legal, salary,
diversity, "are you a bot") the AI is not given the answer and may choose only with `ANSWER`.
Passwords, codes, robot checks and file boxes are never operated. fill.js runs the plan with a
check before each step (the node is there and drawn), presses only what `sends()` allows, and
reads the box back at the end; on any failure it stops and the box stays left for the
candidate.

**Recipes.** A plan that read back is kept by the control's kit, a hash of the snapshot's
structure (tags, roles, types, class-name families, nesting; never its words, worked out the
same way in fill.js `opKit` and `formlearn.kit_of`), in `browser/recipes.json` in the
candidate's folder, with success and failure counts, the last day it worked, the site and
provenance `ai`. A choice named by the answer is kept as `ANSWER`; a plan that only fits this
answer (a click on the answer's own pill) is not kept. The form's payload carries the recipes
that are not quarantined; fill.js tries the kit's recipe before asking the AI and reports each
run (`/api/filler/operated/{app}`). A recipe that fails twice in a row is quarantined and the
AI is asked again; its new plan replaces it once it works.

**The compiler: `ja forms learn`** writes `learned.json` in the candidate's folder, three kinds
of rule, each with scope, counts, last-verified date and provenance, quarantined when anything
counts against it:
- label aliases (global, from the answer bank only): labels the candidate answered themselves
  with the same value of 4 or more characters that is not a yes/no, sharing a word of 4 or more
  letters ("LinkedIn profile", "LinkedIn URL"). Used in `/answer` for a wording the bank does
  not have, for typed boxes or where the value is one of the choices; never sensitive ones.
- option synonyms (global): the AI's `choose_option` picks (logged in `browser/choices.json`,
  never for sensitive questions) count once when the application was sent and the candidate did
  not change that question, against when they changed it; promoted at 2 with none against.
  Used in `/choose` before the AI.
- site traits: `upload_wait` where at least two runs ended with the CV not attached; fill.js
  then waits 4 seconds before the first file goes in. Two more such runs after it was set
  quarantine it.

**`ja forms report [--days 7]`**: the reasons fields were left most, the fill rate
(filled and kept over filled, kept and left), AI calls of the form kinds per form (from
`agent_calls`, all calls of those kinds in the period, answers written ahead included), forms
on sites seen before with nothing left for the candidate, and recipes in use or quarantined.

## The test bench

Fixes so far were made form by form, after a form broke for the candidate. The bench stops
that: one small page per control type in each common kit, plus one saved real form per
platform, filled by `fill.js` running exactly as in Visaly's browser (a content script, in
its own world, which is where the Greenhouse upload failure showed). Each page reports which
fields held. It runs on Windows and Mac on every push.

The bench lives in `tests/bench/` (one page per kind of control) and `tests/test_bench.py`;
it runs on Windows and Mac in the GitHub checks. Pages so far: native controls; searchable
lists (one fed from the server as you type); choices drawn as buttons, divs and a list behind
a button; dates as three lists, a typed date in a set shape, a phone with its code apart;
hidden and drop-area uploads, a rich text editor, a consent tick and a typed signature;
labels found the accname way (aria-labelledby, title, table rows, text beside the box);
a keystroke mask and a box that puts back its own state.
First run: 27 of 33 controls held; after the fixes, 33 of 33; with labels and typing, 45 of 45.

## Order of work

1. The AI working ahead (Greenhouse and Recruitee first, then the others).
2. The test bench: control pages per kit, then a saved form per platform; a score per control.
3. Drivers rebuilt behind the bench, with read-back after every field; AI for unknown controls.
4. Platform recipes for the first ten platforms, each with its saved form on the bench.
5. A weekly report of the controls and question kinds that failed most on real forms
   (`form_issues`), so the next fix goes where it helps most.

In the candidate's browser Visaly never presses Next or Submit; it stops for sign-ins and robot checks, and never creates
an employer account for the candidate.

## Resumable fill sessions: login whenever, fill automatically (Muse Visaly Bit 1)

A form behind a login is a state, not an error. Each application being filled has a
durable *fill session* (`src/ja/fillsession.py`, table `fill_sessions` in the
candidate's own database): target address/host/portal, state
(`ready → filling → waiting-login / waiting-user → verifying → done/parked/expired`),
prepared answers, fields filled and parked with reasons, and an expiry a week after
the candidate was last needed. It survives the browser closing and the app restarting.
No password, code or credential is ever stored; prepared answers are the candidate's
own form answers, already kept with the application.

- **Gates are recognised and named**: sign-in, SSO, two-factor, email code/link,
  account creation, session expired, email-first, robot check, consent. The helper
  classifies in the page and sends only the kind. The candidate is told once, in plain
  words, and never nagged.
- **The watcher**: the helper stays on the gated page polling slowly (1.5s at first,
  then 5s, then 15s) with a minute heartbeat, for as long as the session lives — so
  signing in an hour later resumes filling by itself, worker first, AI only for
  undecided questions. If the browser was closed, any later page load in Visaly's
  browser is offered the waiting sessions again, and reaching the form resumes it.
- **One login unblocks a portal**: when a form resumes after sign-in, other forms
  waiting on the same host are opened one at a time, oldest first, single-flight —
  no stampede, no duplicate fills (a session claim makes duplicate tabs/triggers
  harmless; a claim whose browser vanished frees itself).
- **Resume reconciles before writing**: values the page kept are left, values it
  wiped are written again, values the candidate changed are left alone, and new
  conditional fields are answered like any other question. Answered questions are
  never re-asked: answers come from the session, the application's saved answers and
  the answer bank, in that order of freshness.
- **Never signing in is fine**: after a week the session expires gracefully; the
  answers stay in the bank, and opening the form again starts a fresh session.
- Boundaries unchanged: Visaly never types a password or code, never gets past a
  robot check, never creates an account, and never presses Submit. The automatic
  sender still parks `NEEDS_ACCOUNT[<kind>]` with the same plain reason; `ja retry`
  remains as a manual fallback, not a requirement.

## Completeness accounting: no field missed silently (Muse Visaly Bit 2)

One inventory of a form can lie by omission, so every step is inventoried
three independent ways and the inventories are reconciled into one ledger
(`src/ja/ledger.py`, collector `LEDGER_JS` in `src/ja/forms.py`):

- **DOM**: native controls, contenteditable editors, frames and web
  components, including open shadow roots and same-origin iframes.
- **Accessibility**: interactive roles with accessible names, computed in the
  page. The candidate's browser helper has no Playwright/CDP, and one
  collector judging both the helper and the automatic walker beats two
  readings that can drift; no new dependency, same on Mac and Windows.
- **Keyboard**: what sequential Tab focus actually reaches.
- **Real accessibility tree (Bit 25, walker only)**: Chromium's own tree
  via CDP (`Accessibility.getFullAXTree`, `src/ja/cdp_a11y.py`), a fourth
  witness reconciled the same way. It sees controls the in-page
  computation misses (a zero-height aria textbox parks as a disagreement
  rather than vanishing); ignored/hidden nodes are not witnessed;
  candidate values are read for presence only, never kept. The helper in
  the candidate's browser has no CDP and keeps the three in-page
  witnesses; any CDP failure degrades gracefully to them. Measured
  about 16 ms on the fixture.

Every interactive element ends with a disposition — filled, parked with a
plain reason, honeypot (never filled), not-a-question (buttons, links,
navigation, hidden fields, sign-in boxes), or uninspectable with a reason
(a closed web component, a form-sized frame from another site, a drawn
canvas box). Radio/checkbox groups, date segments, phone country+number and
multi-selects count once; duplicate labels stay separate questions; a
signature pad parks for the candidate. A control one inventory sees and
another misses — a div-soup tab stop, an aria-hidden focusable, a
hidden-but-required box — becomes a parked item, never a silent skip. An
optional known question with no answer is dispositioned but is not presented
as work; a required question parked, uninspectable or unaccounted for blocks
the "filled" verdict everywhere: the card does not say the form is filled,
the fill session is recorded parked (never done), and the automatic walker
does not advance or submit over a control it could not read. The ledger
summary (counts, parked items with reasons, verdicts — labels and reasons
only, never answers) is kept with the Bit 1 fill session
(`ledger_json`, migration 0012) and shown on the card as one plain line:
"Checked every box on the form: N filled, M left for you, …".

Re-inventory happens at every step's final check and on every later round, so
conditionally revealed fields, re-rendered steps and fields appearing after
an upload/CV parse are accounted when they appear. Login walls still win:
the Bit 1 gate parks before any ledger runs, and sign-in boxes are never
counted as application questions. Measured overhead on the bench pages is
about 5–11 ms per step including the browser round-trip; no fixed sleeps
were added. Honest limits: a control with no role, no tab stop and no native
element (a click handler on a plain div) is invisible to all three
inventories — that is Bit 8's vision rescue; a closed component or
cross-origin frame can be accounted and parked, not read.

## The form zoo: proof per control kit and ATS (Muse Visaly Bit 3)

`tests/zoo/` holds 21 self-contained fixture pages (123 expected controls)
reproducing each kit's real behaviour in vanilla JS — native HTML, React
Select, MUI, Ant Design, Radix/Headless UI, Chakra/PrimeReact,
Select2/Chosen, calendar and segmented datepickers, intl-tel-input phone,
rich text, dropzones, virtualised and async lists, masked inputs,
multi-select chips, yes/no button pairs, add-another blocks, a signature
pad — and each ATS shape (Greenhouse, Lever, Ashby, Workday multi-step,
SmartRecruiters, iCIMS, Taleo, SuccessFactors, Workable, BambooHR) as a
structural/behavioural reproduction. No CDN or vendored framework (the
driver is what is under test; nothing is fetched in tests, same on Mac and
Windows), no scraped employer pages, fictional profile only. The manifest
(`tests/zoo/manifest.json`) indexes kit/ATS, expected controls and parked
dispositions so future bits add fixtures easily; `tests/zoo/README.md`
explains how.

Gate (`tests/test_zoo.py`, real Chromium under `JA_TEST_RENDER`, in CI on
Windows and Mac): per fixture the Bit 2 ledger inventory finds 100% of the
expected controls (duplicates counted), the worker fills each one verified
by reading the page's own state back, or parks it with a reason — the
required signature pad parks and blocks the filled verdict — and Submit is
never pressed. Static manifest tests run everywhere.

The zoo forced these general driver/ledger fixes (behaviour-based, no
fixture hacks): a form drawn mostly as lists/choices is recognised as a
form; multi-selects (native, chips, Select2) take every named choice and
only those; tick-box groups tick every named choice; switches are read and
set both ways; sliders are set within their bounds with events; readonly
calendar datepickers are opened, month-walked and day-pressed; segmented
DD/MM/YYYY boxes fill as one date; an intl-tel country menu is chosen by
dial code and only the national number typed; virtualised lists are
scrolled window by window until the choice is drawn; an already-open list
is not toggled shut when picking the next chip; the ledger counts listbox
buttons, pressed-button groups, switches, file uploads and signature
canvases as the questions they are (named by their group/legend, phone
composites by the number's label), and an open choice list is not a second
question. Existing values are replaced (clearable combobox, wrong email),
async/type-ahead options are waited for, grouped options work and disabled
ones are never taken, conditional and add-another fields are filled on
later rounds, an upload parse-prefill overwrite is put back, and DMY/MDY/
ISO date shapes are honoured. Honest limit: these are faithful simulations,
not the real kits or live ATS pages — real-kit drift is what the bench's
saved forms and later bits keep proving against.

## Smarter question understanding (Muse Visaly Bit 4)

The worker now recognises the same question said differently, without a
model and without a download. `src/ja/understand.py` canonicalises a label
(synonyms plus DE/FR/ES/NL phrasing for identity, contact, work
authorisation, salary, notice, relocation, start, experience, licence,
nationality) and scores it against per-category prototype wordings —
taxonomy examples included — with TF-IDF cosine over word/character
n-grams blended with RapidFuzz (already a dependency). No Model2Vec/
fastembed model is bundled: a model download and per-platform wheels
would break the offline installer on an 8 GB machine for a gain this
matcher already covers; the scorer sits behind `classify()`/`bank_match()`
so an embedding scorer can swap in later behind the same interface.

Confidence discipline is explicit: a category needs score ≥ 0.55, a
0.07 margin over the runner-up and a distinctive shared word; reusing a
banked answer for a differently-worded question needs ≥ 0.80 with a
0.08 margin, the same form section, and options the answer fits. Ties
and near-misses go to the AI or park — never a guess. Other-person,
diversity, automation-check, compound and barred-essay wordings never
classify here; negated questions classify and the existing guard turns
the answer round or parks it. Textareas only ever classify as essays.

Measured on the labelled wording variants in `tests/paraphrase_cases.py`
(97 positives + 20 traps, DE/FR/ES/NL included): worker-only coverage
37/97 (38.1%) before Bit 4 → 97/97 after, wrong fills 0 both ways, trap
false-fills 0. A further 35 variants: 14/35 (40.0%) → 35/35, traps 0.
These sets were used while tuning, so treat 100% as bench evidence, not
a live-form guarantee.

Value formatting (`src/ja/values.py`, self-contained — no
libphonenumber/Babel weight for the shapes forms demand): phone numbers
shaped country-aware (+44 7700 900123, national-only when asked), start
dates in the box's own dd/mm or mm/dd order, salary parsed from
£40,000 / 40.000 € / 40.5k and written number-only when the box wants a
number, country options matched across synonyms (UK = United Kingdom,
UAE = United Arab Emirates). Unknown shapes are left untouched.

Learning loop: a verified high-confidence AI answer is banked with
provenance, category and confidence (`understand.learn`) where the
category is safe to generalise; essay, diversity, legal-declaration,
consent and other-person answers are never learned as reusable rules,
and a candidate's own answer always wins. If a later form refuses a
learned value, the entry is retired (`record_outcome`) and never reused.
Low-confidence AI answers still park and are never banked.

## Faster: prepare ahead, never wait on fixed timers (Muse Visaly Bit 5)

Every fixed sleep on the happy path was audited and replaced with waiting on
the page itself. `fill.js` gained `until(check, cap)` (poll with early exit;
the cap is the old fixed wait, so a slow page gets as long as before) and
`quiet(least, calm, cap)` (MutationObserver: resolve when the page stops
changing). List settling, choice picking, datepickers, calling-code menus,
ticks, suggestions, refused-answer errors, the operator and the final
read-back all wait on their own signal now. Finding the form and watching a
login gate wake on mutation (throttled, so press/guide patience is
unchanged); later rounds wake on mutation with a 5s heartbeat instead of a
1.5s interval. The walker (`forms.py`) no longer waits for `networkidle`
(portals with beacons never reach it, taxing every step up to 5s): it waits
for DOM quiet, capped. Cookie banners, Apply buttons, Submit enablement,
dropdowns (`portal.py`), the helper's result (`handoff.py`, now an Event)
and `formcheck.py` all poll with early exit. Remaining fixed waits are
justified in place: the AI job poll (a local helper), a failed AI job's
backoff and writer retry pauses (rate-limit respect — never hammer), a
learned upload site that gives no ready signal (once, only where learned),
presigned-upload settling (Greenhouse), key-repeat beats, and poll steps
inside the early-exit helpers. A network stall still times out and parks;
nothing hangs.

Answers are prepared ahead for **every** written application, not only
Greenhouse/Recruitee: published questions where the platform publishes
them, otherwise the questions every form asks (work authorisation,
sponsorship, notice, start, salary, relocation, links, why this company,
why you fit) answered by bank/rules first and the AI once for the rest,
while the candidate is still browsing. Prepared answers carry a
fingerprint of the profile revision, job and documents; if any of those
change, the prepared answers are dropped at open and re-prepared, never
filled stale (the candidate's own bank answers always win regardless). A
prepared answer also fills the same question in other words, at the bank's
strict paraphrase threshold with margin. A likely question the AI could
not answer ahead is never remembered as unknown: the real form asks it
again in its real words. Quick fields fill first (plain boxes and choices,
then lists that open, then written answers, files last so a CV-parse
prefill cannot overwrite answers already written; anything it does change
is put back by the existing mend/read-back). Each fill records its timing
(find/fill/total) with the session; a slow portal (find > 8s or fill >
20s) is said plainly on the card, once.

Measured locally, same machine and fixtures, harness waits included (so
the product gain is understated): zoo subset (native, react-select,
virtualised, Workday, Greenhouse) 24.1s before → 15.9s and 16.0s after
(−34%); per fixture react-select 5.4→2.9s, virtualised 6.4→3.9s, Workday
6.1→4.6s, Greenhouse 3.8→2.5s, native 2.4→2.0s. Bench suite 33.0→27.8s,
45/45 held. Full zoo 55.0s for 21 fixtures, every expected control held
or parked with its reason, Submit never pressed. Full suite 717 ran /
1 pre-existing error / 133 skipped (baseline 710/1/133; +7 speed tests
asserting wait mechanisms and cache behaviour, not wall-clock bounds).
Honest limits: timings are local fixtures, not live portals; a real
employer's slow network still takes as long as it takes — the gain is
that Visaly no longer adds its own fixed waits on top, and says so when
the portal is the slow part.

## Multi-step & conditional forms end-to-end (Muse Visaly Bit 7)

A form is a small state machine, and it is now read as one
(`src/ja/steps.py`, shared by the helper and the automatic walker). Every
step seen is recorded in a **step graph** kept with the Bit 1 fill session
(migration 0013): order, the page's progress claim ("Step 2 of 5", a
percentage, DE/FR/NL/ES wordings), fields and their dispositions, the
branch choices taken, and how long the step took. Labels and dispositions
only, never answers. If an earlier branch answer changes, the steps after
it are marked **stale** — they were filled under the old branch — and are
checked again as the candidate goes through; a stale step, a required
parked box, or a review mismatch blocks the "filled/done" verdict exactly
as a required unaccounted box does. The card tells the truth about where
you are: "Step 2 of 3", and "press Next yourself — Visaly fills the next
step by itself" instead of always saying Submit. A progress claim that
contradicts the graph is never believed over it.

- **Conditional logic**: after filling, the step is inventoried again and
  what an answer revealed, made required, or fed with choices (a dependent
  country → state list) is filled in the same visit, in bounded rounds,
  until the step stops changing. Questions that stop applying are
  dispositioned, not left stale. A dependent list handled as left while it
  had no choices is retried when its choices arrive.
- **Navigation**: next / back / save-and-exit / edit / submit are told
  apart by their words. A review step whose only button says "Continue" —
  a press that may send the application — is never pressed by Visaly; the
  candidate checks and presses it. Save-and-continue and draft-saved
  states are recognised and kept with the session.
- **Validation**: errors are tied back to their fields (aria-invalid and
  its message, error words beside the box, summary links). A format error
  the worker can put right without changing meaning — a date in the shape
  the page named, a salary without its commas, an email's case, a link's
  missing scheme — is fixed once and the step advances; an error about an
  earlier step goes Back (bounded) in the walker; everything else parks
  with the page's own message in plain words. In the helper, validation
  that only appears after the candidate presses Next is routed to its
  fields on the card the same way.
- **Review sweep**: the summary step's shown answers (definition lists,
  tables) are compared with what Visaly filled, phone/date/number shapes
  forgiven. A mismatch parks before anything is sent and is named on the
  card; labels a summary abbreviates away are listed not-shown, not
  failed. Edit-from-review remains the candidate's press in the helper.
- **Add-another**: blocks are opened to match the profile's history and
  education entries — never beyond them, duplicates refused, and a block
  is never removed without the candidate. Duplicate labels take each
  entry's own value in order (the second Employer box is the second job).
- **Expiry and length**: signing out between steps parks waiting-login
  with the graph kept, so resume knows where the form got to; long forms
  run to 20 steps with a per-step timing budget, and a step that keeps
  coming back is parked as a loop instead of pressed forever. A sparse
  first step (a name box, one choice, "Step 1 of 3", Next) is recognised
  as the form it is.

Proof: `tests/test_steps.py` (pure readings, session persistence, and
walker fixtures — conditional reveal + dependent list, validation fix,
review mismatch, review Continue never pressed, add-another, expiry
mid-step, eight steps then review) and the zoo's `flow-multistep` fixture
(branching, conditional reveal, dependent country → state, progress card)
at 6/6, Submit never pressed by the helper.

## Vision rescue for the leftovers (Muse Visaly Bit 8)

One honest gap remained after Bits 2–7: a control with no semantics at all —
a canvas dropdown, a div-soup yes/no, an icon-only choice, a star rating
drawn as pictures. The ledger accounted for it and parked it, but the worker
could not read it. Vision rescue (`src/ja/vision.py`) is the bounded last
resort for exactly those parked items, and nothing else:

- **Trigger**: only ledger leftovers parked as unread / uninspectable /
  disagreement, required first, at most 3 per step and 6 vision calls, after
  the worker pass — never a whole form the worker already handles, and never
  blocking the quick fill. Signature pads, robot checks, sign-in/2FA/code
  boxes, diversity/legal/other-person questions and honeypots are never
  looked at or acted on; they park for the candidate exactly as before.
- **Privacy — what leaves the computer**: a screenshot *crop* of the one
  drawn control (plus room above for its drawn label), never the full page
  with the candidate's other answers. The crop is held in memory, written to
  a private temp folder only for the call to the candidate's own configured
  writer CLI (Claude/Codex, `hosts.invoke_vision`), and deleted with the
  call. It is never stored in the repo, the candidate folder, or logs, and
  no new cloud service is introduced. The candidate's answer is never sent:
  vision only says what the control is and where its choices sit. The local
  backup writer is text-only, so there is no local vision path and no model
  download (OmniParser was not vendored: a heavy model for a rare leftover
  is not justified on an 8 GB machine); with no vision-capable writer the
  control parks honestly as "needs your eyes".
- **Worker executes and verifies**: the proposal is checked strictly (kind,
  label, confidence ≥ 0.75, points inside the crop as shares of its size, so
  display scaling cannot shift the click). The worker matches its *own*
  saved answer — through the same resolver as every field, sensitive
  questions parked — to a proposed choice; no match or an ambiguous match
  parks, never guesses. A dropdown that opens gets one second look. The
  click/type is the worker's, geometry is re-read after scrolling into view
  (never stale after scroll/resize), and verification is the page state
  actually changing (class/aria/data/hidden value/canvas pixels) plus the
  ledger re-check counting the verified drawn box as filled. A hallucinated
  or inert control parks with nothing sent and no second blind click.
- **Learned kit fingerprint**: a verified rescue is kept in the host recipe
  as a fingerprint (structure + size/aspect buckets, never words or answers)
  with the click as a share of the control's own box, so the same drawn kit
  is operated deterministically next time, wherever it sits — only when the
  saved answer still matches the learned choice. A learned kit that fails
  verification twice is quarantined, like operator recipes. The same
  guardrails as Bit 4 learning apply: nothing sensitive is ever learned.
- **Helper path**: the in-page helper cannot screenshot the candidate's tab,
  so drawn controls there park with the plain reason "Visaly could not read
  this box — it needs your eyes"; the automatic walker's vision rescue is
  what operates them.

Proof: `tests/test_vision.py` (18 tests: leftover selection and never-touch
guardrails, proposal/confidence/answer-matching discipline, crop geometry,
fingerprint learning, proposer privacy and crop deletion, verified-drawn-box
ledger accounting; plus real-Chromium walker fixtures with a deterministic
stub proposer — div-soup yes/no and canvas star rating rescued, verified and
learned, second run operated with no vision at all, hallucinated point parks
with nothing sent, no-vision parks). Zoo fixture `kit-drawn` (div-soup +
canvas parked honestly in the helper, required ones blocking the filled
verdict). Full suite 775 ran / 1 pre-existing error / 158 skipped (baseline
756/1/154; +19 tests); zoo 23 fixtures all held or parked, bench 45/45.
Honest limits: real vision-model quality is untested here (stub proposer in
tests; the writer CLI's image path is exercised only by construction), a
click that changes state wrongly can still verify as changed, cross-origin
iframe contents are cropped as drawn pixels but their inner state cannot be
read back, and walker browser tests need a sandbox-capable machine (CI
Mac/Windows) — locally verified with sandbox off in a throwaway copy,
product code unchanged.

### Vision quality, measured (Bit 17)

`ja forms vision-bench` scores 32 labelled drawn-control cases through
the same validation/execution guardrails: stub failure shapes by default
(perfect/offset/hallucinated/duplicate/wrong-label all end hit-or-park,
never unsafe; centre-pull/swapped geometry is measured honestly), and
`--writer` or `--local` renders the cases to score a real proposer on
this computer — unsafe clicks must be zero. Guardrails hardened from the
bench: per-kind confidence floors, edge/close-choice/wrong-label
rejection, rating order, slider-scale monotonicity, high-confidence
dropdown opening, learned-click bounds, privacy-scaled crop padding, and
a confirmation look after a choice click. Local models were evaluated
on paper (`docs/VISION-LOCAL.md`): no bundled download; an optional
localhost-only Ollama proposer (`VISALY_LOCAL_VISION_MODEL`, a model the
candidate already runs) backs up only when no writer vision exists.
Real eyesight is proven by running the bench with the candidate's own
writer/model, and ultimately on live forms.

## The learning database: structure only, opt-in (Muse Visaly Bit 9)

Bits 1–8 each learned something in their own corner: episodes, operator
recipes by kit, compiled aliases/synonyms/traits, vision fingerprints. Bit 9
gives that learning one structure-only record (`src/ja/structure.py`,
`structure_learning` in the candidate's own `profile.db`, migration 0014)
and one safe way to share it.

**What is kept.** Three kinds of lesson, and nothing else:

- *question kind*: a wording kept only as a hash (never its words) → the
  question kind it was verified as, the control kind, and the host where it
  was seen;
- *kit driver*: a control kit fingerprint → driver steps in the fixed verb
  language, with the answer always the placeholder `ANSWER` (a plan that
  names a choice in words stays a local recipe, never structure);
- *host trait*: a site habit such as `upload_wait`, by host.

No answer, candidate value, prose, screenshot or URL is stored — host only,
and only where the lesson is per-site. Sensitive kinds (diversity, legal,
salary, work authorisation, convictions, declarations, consent, essays,
other-person and robot-check wordings) are never learned, never shared and
never applied from learned structure, whatever a pack claims.

**How it is used.** Before the AI, after the worker's own rules and the
paraphrase matcher: a verified wording→kind lesson lets the worker answer
from the candidate's own facts with no model call (`screening.resolve`,
source `learned`). Kit drivers join the operator recipes the helper tries
before asking the AI; the candidate's own recipes always stand over learned
structure. Lessons are recorded from verified outcomes only — a field read
back as filled, a recipe that worked, a trait the compiler derived — and a
candidate changing Visaly's answer, or a form refusing it, counts against
the lesson. Confidence decays with time since last verified (half-life a
year; clock skew decays nothing), success reinforces it, failure cuts it,
and two failures in a row quarantine the entry. A site redesign therefore
retires its own stale lessons instead of breaking forms with them.
Conflicting kinds for one wording with no lesson for this host are
ambiguous and teach nothing.

**Sharing is opt-in and file-based.** Off by default. The candidate turns
it on in Settings (or `ja forms sharing on`), previews exactly what would
leave (`ja forms export-structure --preview`), and exports a pack file
themselves; importing is likewise a file they choose. Nothing is uploaded
and there is no server. A pack is built from allowlisted fields only and
re-validated entry by entry: question lessons travel host-free as hashes,
only lessons verified here (a wording or trait at least twice, a kit driver
once — it read back) and still in use are exported, and any string that
looks like an email, URL, long number, token or query string refuses the
entry. Import is strict the other way: format and version checked, size
and entry caps, extra keys (a smuggled label or answer) refused, sensitive
kinds refused, hosts must be plain site names, driver steps must use the
fixed verbs with `ANSWER`, counts capped, future dates clamped. Imported
knowledge starts at lower confidence than the candidate's own, never
overrides it, is quarantined on its first local failure until it has proved
itself on this computer, and is never re-exported.

**Candidate control.** Settings shows what has been learned in plain words
(counts and sites, never answers), the sharing toggle with its explanation,
export preview/download, pack import, and forget-this-site / forget-all
(`ja forms structure`, `ja forms forget-structure --host <site>|--all`).
Forgetting structure never touches the candidate's answers or profile.

## Candidate experience: the card always tells the truth (Muse Visaly Bit 10)

Bits 1–9 made the filling resumable, accounted, proven, smarter, faster,
route-aware, multi-step, vision-rescued and learning. Bit 10 makes every
surface *say* the same truth about it. The card on the form, the Application
desk, the queue card, the panel beside the form and the daily digest used to
each word an application's state in their own way; one of them could say
"filled" over a required box that was parked, unread, stale or contradicted
by the review page (the slow-portal note literally overwrote the
left-for-you card with "The form is filled in.").

**One status model.** `src/ja/status.py` derives one status per application
from its fill session (Bit 1), ledger summary (Bit 2) and step graph
(Bit 7), plus live facts only a surface knows (an error, a lost helper, a
queue position): `waiting-login` (the gate kind in plain words — sign-in,
SSO, code, account creation, signed out, robot check — resuming by itself,
hour-later wording with no nagging), `filling` (step x of y where known),
`waiting-ai`, `slow-portal`, `filled-check`, `left-for-you` (parked reasons
grouped in plain words, long lists collapsed with true counts),
`route-stop` (already applied / closed / email-apply / age / paywall /
geo), `expired` (answers kept, nothing re-asked) and `error` /
helper-disconnected. The hard rule is enforced in the model, so no surface
can break it in wording: `filled-check` — the one green, done-sounding
state — only when nothing required is parked, unaccounted for or
uninspectable, no step is stale, the review page agrees and the CV is
attached. An error is never green. AI-written answers are marked as the
AI's everywhere they are shown (card outline, desk badge, status detail);
the candidate's own and the worker's rule answers never are. The in-page
card mirrors the same rules and headlines in fill.js, where it must decide
before the server is asked; the slow portal is now named once, inside the
same card, never overwriting what is left for the candidate.

**One-tap actions, safe and idempotent.** Resume/open the form (the Bit 1
single-flight claim and the task queue's same-task dedupe make repeats
harmless), answer parked questions inline, edit an AI answer, retry,
forget what Visaly learned about this site (Bit 9), and set aside
(dismiss, reversible). Inline answers go through one path
(`src/ja/inline.py`): provenance `candidate`, the candidate's edit wins
over the AI's, merged into the application's prepared answers and its fill
session and taken off the parked list — so an open form's later rounds fill
it live and a resumed form never re-asks it. Banking is guarded in
`screening.remember` itself, whoever asks: diversity/personal, legal and
other-person answers are never banked as reusable; they stay with the one
application they were given for (the candidate's standing answers in
Settings remain where they may choose to keep personal ones). Clearing an
answer withdraws it and parks the question again honestly. Answering never
sends anything; Submit stays the candidate's, and the queue's consented
"Save and send" is the only path that also retries a send.

**Digest without nagging.** One message per application state change,
grouped by portal sign-in (one login, every waiting application named) or
by parked reason, duplicates collapsed, and a status fingerprint (same
state + same reasons) remembered across digests so an unchanged wait is
never re-told; a changed state is told once. A slow portal shares the
filling fingerprint, so slowness alone never generates a message.
Multiple applications waiting on one portal show their queue position and
that they fill in that order.

**Accessibility, within the existing identity.** The card, desk and panel
were beautified only inside Visaly's current look (spacing, hairlines,
calmer tones, darker small text for contrast — the faint tone now clears
4.5:1 on white). Keyboard focus is visible on card and desk buttons, focus
order is the reading order, status changes announce through a polite
`aria-live` region once per change (the panel polls but redraws only when
something changed, so it is not chatty), `prefers-reduced-motion` stops
the card spinner, smooth scrolling and panel/desk animation, and the
wording is plain throughout.

**Languages.** The card and desk have no i18n pattern to extend: every UI
string is hardcoded English (the multilingual work in Bits 4/7 is about
reading employers' forms, not Visaly's own words). Translating the card
into DE/FR/ES/NL alone would make surfaces disagree in language, so Bit 10
keeps one language consistently and documents the gap here rather than
half-translating; a real localisation pass would translate card, desk,
panel and digest together.

Proof: `tests/test_status.py` (24 tests: every state, blocked-filled
wording for parked/unaccounted/stale/review/CV, gate kinds, hour-later,
step x of y, slow named once, route stops, expired, error/disconnected
never green, grouped/collapsed parked lists, queue positions, fingerprint
no-nag, digest grouping and cross-digest no-retell, inline banking /
provenance / sensitive-legal-other-person guard / AI edit / clear
re-parks, and accessibility fixtures for aria-live, focus and
reduced-motion). Full suite 815 ran / 1 pre-existing error / 158 skipped
(baseline 791/1/158; +24); bench 45/45 and zoo 23 fixtures held or parked
(render gate 33 tests OK); web bundle rebuilt with the repo's own build.
Honest limits: the in-page card mirrors the status rules in JS rather than
calling the Python model (it must decide on the page, before the server is
asked), so the two are kept to the same headlines by test, not by
construction; no screen-reader session on a real Mac/Windows machine was
run here; UI language remains English only, as above.

## Live proof: measured runs on real forms (Muse Visaly Bit 11)

Fixtures prove behaviour; only live forms prove coverage. Bit 11 adds
the measuring instrument, not new filling behaviour: a structure-only
scorecard (`src/ja/liveproof.py`, migration 0015, `ja forms live-proof
record|list|export|snapshot|fixture`) kept in the candidate's own
database. Per run it records the system/host (never a URL — paths,
queries and tokens are discarded on the way in), fields found, filled,
parked and corrected by the candidate, required unaccounted, elapsed
time, stalls, the bit exercised, the Bit 10 truthful outcome
(filled-check / left-for-you / route-stop / expired / error; a run
recorded while waiting counts as left-for-you, never filled), and one
failure category from a fixed taxonomy — login, consent, overlay,
discovery, driver, understanding, validation, review, vision, slow,
other — each with a plain definition in code and in
`docs/LIVE-PROOF.md`. Counts derive from the fill session (Bit 1), its
ledger summary (Bit 2), step graph (Bit 7) and field events; the
candidate adds only what Visaly cannot know: their correction count and
the failure category. There is deliberately no free-text note field:
no answers, values or prose can enter the scorecard, and the markdown
export the candidate sends back is scrub-checked as a whole (a poisoned
row redacts rather than exports).

A failure becomes a fixture, not a story. `snapshot` captures a form's
structure anonymised under Bit 9's discipline: control shapes and kinds,
employer wording genericised (a safe question kind becomes its generic
name, anything else "Question N", sensitive labels keep shape only with
no wording and no hash), options genericised except a plain Yes/No pair,
password/robot controls dropped, and candidate values never read — the
input is allowlisted, so a value key cannot leak. `fixture` converts a
snapshot into a form-zoo skeleton (HTML with fictional answers plus a
manifest entry draft, padded to the gate's three-control minimum); a
human reproduces the exact kit behaviour that failed before it joins
the zoo, so the skeleton guarantees structure, privacy and gate shape,
not the failure itself. The candidate-facing run book is
`docs/LIVE-PROOF.md`: backup, side-by-side test copy on its own port
with copied data (the existing install and real data untouched, the
installer's second-copy rule respected), five chosen form types, never
submit during proof, record/export, rollback, Windows parity. Bit 11
stays in progress until live scorecard evidence is back; that evidence
orders Bit 12's hardening.

## Guided mode + wrong-account (Muse Visaly Bit 13)

The unreadable remainder — closed shadow components, frames from another
site, drawn boxes vision could not settle — used to park with a reason and
leave the candidate to find the box themselves. Guided mode
(`src/ja/guided.py`, card in `fill.js`) walks them to exactly those boxes,
one at a time: the card names the box by its visible label (or nearby
parent-page words), an outline highlights the element itself in this page,
the candidate clicks and fills it once, and a fresh ledger verifies the
box is now accounted for (`filled-by-candidate-assisted`, marked assisted
in the ledger so no surface claims Visaly read it). A different box
changing while the target still parks is a verification mismatch and
re-parks with plain words; skip or a five-minute timeout leaves the box
parked honestly; the queue is required-first and dismissible, and the
highlight respects reduced-motion. Nothing is injected into a
cross-origin frame — the frame element is highlighted, its inside is the
candidate's — and signature, payment/bank, password and robot-check
boxes are never guided into: a payment-like frame is accounted and
parked with no assist offer. A verified guided box leaves a structure
fingerprint (shape only: type/role/kit/size bucket, hashed — no label, no
value) in Bit 9 learning. The automatic walker cannot guide (nobody is
watching), so it parks with the guided queue in its trace and the exact
boxes named in the reason.

Wrong-account detection is privacy-first. Only identity hints the page
itself shows ("signed in as …", an account menu naming an email) are
compared, locally, against the name/email in the candidate's own
profile; the observed identity is never stored, echoed or sent — the
result is a state and plain words. A different full email or a full
different name is a strong signal: filling parks asking, the candidate
either switches account themselves (the session waits and resumes, Bit 1)
or confirms a shared/family/work account, which is remembered per host
as a structure trait and never asked about again there — and never
shared in a pack. Initials, a common first name, or the candidate's name
at another email domain are weak signals that only ever mention it in
passing; they never block. No hint, or an SSO identity-provider chooser
page, means no claim at all. Visaly never signs anyone out and never
types credentials. Bits 11 (live runs) and 12 (hardening from that
evidence) remain pending live evidence; Bit 13 does not fake either.

## Non-web forms: PDF, Word and apply-by-email (Muse Visaly Bit 14)

The same worker/accounting/truth rules beyond web pages
(`src/ja/docforms.py`). Every field a document asks is inventoried and
dispositioned through the Bit 2 ledger — filled only when read back
from the written copy, otherwise parked with a plain reason — so a
document is called filled only when no required field is unaccounted
for. Answers come from the same order as a web form: bank, rules,
paraphrase, learned structure, then the AI as backup for what the
worker cannot decide (`ja forms document --no-ai` is worker-only).

- **PDF AcroForm**: text, multiline, comb (length-capped), checkbox,
  radio groups, single/multi choice, date and salary formatting,
  duplicate labels accounted separately. A filled copy is written to
  the candidate's data folder (`documents/`, named "… — filled by
  Visaly (check before sending).pdf"); the original is never touched
  and nothing is submitted. Encrypted PDFs park (Visaly never handles
  passwords); scanned/image-only PDFs park as needing the candidate's
  eyes — no OCR download is justified on an 8 GB machine.
- **Word (.docx)**: form tables (label cell beside a blank answer
  cell), `{{placeholder}}` and `[placeholder]` tokens, and Word
  content controls (structured document tags) are filled in a copy,
  keeping the answer cell's formatting reasonably. A document with no
  form shape parks as a document, not a form.
- **Google Forms / Typeform / Microsoft Forms**: zoo fixtures
  (`service-google-forms`, `service-typeform`, `service-ms-forms`)
  reproduce sections with Next, div-drawn radio choices, one-question-
  at-a-time with OK/Enter advance, branching follow-ups and rating
  buttons; the existing helper fills them and Submit is never pressed.
  Login walls on these services are Bit 1's resumable sessions.
- **Apply by email**: `ja forms email-draft` parses the posting's
  questions from its body, answers them under the candidate's covering
  words, attaches the CV/cover letter, and writes a draft `.eml`.
  It is never sent — the candidate opens, checks and sends it.

Sensitive, legal, declaration, consent and signature fields always
park for the candidate on documents: Visaly never signs, never forges
a signature, and never ticks a declaration. Dependencies are the
already-shipped optional render ones (pypdf, python-docx); when they
are missing the document parks with that reason instead of failing.
Proof: `tests/test_docforms.py` (generated fictional PDF/DOCX, read-
back assertions, encrypted/scanned parks, email draft never sent) and
the three service fixtures in the zoo gate. Limits: PDF field labels
come from the field's alternate name or its coded name, so a form with
meaningless field names and no alternate names will park more; DOCX
free-text blanks without table/placeholder/control shape are not
guessed at; real Google/Typeform/Microsoft pages are simulated, not
live-proven (Bits 11/12 still pending live evidence).

## Adjacent steps: scheduling, references, onboarding (Muse Visaly Bit 15)

What surrounds the application, in `src/ja/adjacent.py`, under the same
rule: Visaly prepares and records, the candidate decides. The gate sits
inside `screening.resolve` (and document forms via `docforms`), before
bank, rules or AI, so a parked adjacent field is never answered or
learned from.

- **Interview scheduling**: the candidate's availability rules (time
  zone, weekday windows, blackout dates, minimum notice) live only in
  their data folder (`adjacent.json`, owner-only). Offered slots are
  ranked against the rules and shown in the employer's zone and the
  candidate's, explicitly — a slot with no zone is refused, never
  guessed; taken, too-soon, blackout and outside-window slots are
  refused with reasons. Proposals book nothing: the candidate confirms
  the exact slot (`ja forms adjacent confirm-slot --i-confirm`), Visaly
  records it, and the employer's confirm button stays their press. No
  calendar is read, and every proposal says a slot may still clash.
- **References**: the candidate supplies the referee — never invented,
  never the candidate themselves — and confirms the referee agreed to
  be contacted before a draft is prepared. The exact words are the
  candidate's to approve and send; Visaly never contacts a referee.
  Referee-consent questions on forms park for the candidate.
- **Onboarding**: ordinary profile fields are prepared from the
  candidate's own facts; bank, tax and identity numbers, right-to-work
  declarations, signatures and document uploads park with plain
  reasons. Those answers are never banked, learned or shared
  (`screening.bankable` refuses them whoever asks). Offer/contract
  signatures park the same way.
- **Assessments always park**: aptitude, coding, personality and
  video-interview questions are recognised by page and by field shape
  and left untouched with a plain reason. Visaly never sits a test,
  writes assessment answers, or rehearses them.

CLI: `ja forms adjacent availability|propose-slots|confirm-slot|
reference|classify|onboarding-plan`. Proof: `tests/test_adjacent.py`
(zone/DST conversion, taken/blackout/notice refusals, confirm gate,
referee self/consent, onboarding dispositions, bank refusal, resolve
gate with zero AI calls) and four zoo fixtures (`flow-scheduling`,
`flow-reference`, `flow-onboarding`, `flow-assessment`). Limits:
scheduling shapes are simulated; a real employer's slot list must be
given to `propose-slots` as JSON until live evidence (Bits 11/12)
shows which scheduling pages to read directly.

## Smarter still, measured: concept scorer + active learning (Muse Visaly Bit 16)

Decision, on evidence: **no model download.** A new held-out bench
(`HELD_OUT_2`, written before implementation) exposed the Bit 4 matcher:
13/35 classify-only, with wrong fills including a partner-contact trap.
Instead of Model2Vec/fastembed (model fetch, native wheels, installer
weight on an 8 GB offline Mac/Windows product), the matcher gained a
deterministic local semantic layer: taxonomy-derived concept features
("rota/nights/weekends" meet shifts; "arrange a visa" meets sponsorship;
"pay you would accept" meets desired salary, not current) inside the same
TF-IDF cosine, same thresholds (0.55, margin 0.07), same traps. An
optional external scorer may register behind `understand.register_scorer`
as an extra; absence is the supported state and a broken extra can never
break filling.

Measured after: held-out-2 classify-only **29/34, zero wrong, zero trap
fills**; worker (rules + matcher) **30/34**; original bench worker
95/97 and held-out 35/35, zero wrong throughout; ~1.3 ms/label. The
partner/wife/husband/parent contact trap is now guarded in
`screening.another_person`, and consent/screening wordings never
paraphrase-classify.

Active learning: when a parked wording's best safe reading is weak but
unambiguous (confidence ≥ 0.40, margin ≥ 0.08, safe category only), the
candidate answering it inline confirms that reading as a
candidate-provenance structure lesson (migration 0016): wording hash only,
never the answer, never exported in a pack, undoable via
`structure.forget_question` or the existing forget-learning controls.
Sensitive, legal, other-person and consent wordings teach nothing. On the
held-out bench, 2 of the 5 remaining classify misses produce correct
proposals and none produce a wrong one, so one candidate answer removes
those parks on every later form.

## Pre-submit trust check (Muse Visaly Bit 18)

One final check before the candidate presses Submit anywhere
(`src/ja/trustcheck.py`). It is information only: nothing in this bit
submits, ticks, merges or deletes anything.

- **Every answer, with provenance**: candidate / rule (from the profile) /
  learned / AI / AI best guess / assisted (guided or vision), from the
  sources Visaly already records (`answers.json` sources, best-guess labels
  kept by the helper path, ledger assisted labels). Where no source was
  recorded the check says "source not recorded — check it" rather than
  guessing. Best guesses carry an explicit "check this carefully" warning
  on the desk, the in-page card and the export; AI answers stay marked as
  before. Long lists group by check-first then provenance, collapse past
  eight, and always show true counts.
- **Changed since review**: when the review step is swept, the session
  keeps answer *hashes* with the sweep time (`review_snapshot`). An answer
  edited afterwards — by the candidate inline, a worker refill or the AI —
  is flagged changed-since-review and blocks "ready" until the review page
  is swept again; re-reporting the old sweep never clears the flag.
- **Ready verdict, Bit 10's words**: `status.derive` takes the trust
  check's blockers as its own, so card, desk, panel and digest cannot
  disagree. Required parked/unaccounted/uninspectable, a stale step, a
  review mismatch, a missing CV the form expects, unresolved validation,
  a changed-since-review answer or a declaration problem all block
  "Ready to submit — after your final check".
- **Possible duplicate**: same employer + role exact, or fuzzy (similar
  role/employer, or same host with a near-identical role), from sent and
  declined/dismissed history. Same host with a different role raises no
  alarm. Declined applications are worded as set aside, not sent. It is a
  warning only; the candidate decides.
- **Attachments**: which CV/cover-letter version is attached (name,
  version and date as known); missing blocks ready, a mismatched
  name/version warns. Before any fill reports, documents are listed as
  written for the application, not claimed attached.
- **Sensitive + declarations**: diversity, legal/declaration, work
  authorisation, salary, convictions and other-person answers are flagged
  "check this" and never re-banked by flagging. Consent/declaration ticks
  are candidate-only: the helper reports each tick and who made it
  (candidate, the candidate's own accept-privacy setting, or nobody
  Visaly knows); a tick with no candidate action is flagged prominently
  and blocks ready, as does a required unticked declaration.
- **Edit + keep a copy**: one-tap edit from the check reuses the guarded
  inline path (candidate provenance, banking guard, best-guess cleared,
  edit timestamped, check updated). "Keep a copy of this check (.md)"
  downloads a plain markdown summary with provenance and warnings — the
  candidate's own copy, stored only where they save it; passwords and
  codes are never in it.
- **Accessibility**: verdict announced once per change (`aria-live` keyed
  by the check's fingerprint), keyboard-reachable groups and edits with
  visible focus, existing contrast and reduced-motion rules kept;
  beautified within the current identity only.

Proof: `tests/test_trustcheck.py` (17 tests: provenance incl. honest
unknown, verdict gating, changed-since-review by hash and timestamp,
duplicate exact/fuzzy/same-host-different-role/declined, missing and
wrong-version CV, declaration by candidate/setting/foreign tick,
sensitive flags, grouping counts, export without secrets, review
snapshot + inline edit integration, surfaces carry the verdict). Full
suite 914 ran / 1 pre-existing error (`test_web_batch_writes` child-pipe)
 / 171 skipped (baseline 897/1/171; +17). Limits: the snapshot hashes the
prepared answers, so a value the page itself transformed (a choice
reworded by the form) is judged by the review sweep, not the snapshot;
declaration tick attribution is only as good as the helper's observation
of the page; duplicate history covers applications Visaly knows about.
Bits 11/12 remain pending live proof on the user's Mac.

## Anti-block resilience, part 1: helper first, pacing, profile hygiene (Muse Visaly Bit 19)

Most blocks are false positives: a site seeing behaviour no person
produces. Bit 19 reduces those; it never evades an explicit check —
robot checks and blocks still park for the candidate, and there is no
fingerprint spoofing.

- **Helper first** (`src/ja/workerroute.py`): when the candidate's own
  browser has checked in recently, forms fill there, in their real
  session. The automatic walker is a recorded fallback with a plain
  reason. A host that blocked the walker before (structure trait
  `walker_blocked`, never shared in a pack, plus the robot-check
  memory) is helper-only from then on; no candidate override sends the
  walker back there. Overrides live in `policy.json` under `worker`
  (`route`: helper-first/helper-only/walker,
  `min_spacing_seconds`, `locale`, `timezone`).
- **Pacing**: one form at a time per host, a minimum spacing between
  starts on the same host (90 seconds by default), exponential backoff
  after a warning or block (capped at a day). The autopilot queue
  orders ready applications due-host-first, longest-idle host next, and
  skips a pacing host instead of hammering it. State is host names and
  timestamps only (`worker-pacing.json` in the candidate's folder).
- **Profile hygiene**: the walker always uses the persistent per-portal
  browser profile — cookies, consent choices and sign-in survive
  between applications and storage is never cleared — with the
  candidate's own locale and timezone, consistent every run.

Proof: `tests/test_workerroute.py` (11 tests, clock-injected: routing,
overrides, blocked-host rule, spacing, one-in-flight, backoff,
fairness, profile options, summary privacy). Limits: block rate can
only be measured on live forms (Bits 11/12); helper presence is a
recent check-in, not proof the tab is still open.

## Anti-block resilience, part 2: block taxonomy, per-host memory, official route (Muse Visaly Bit 20)

Sites turn a browser away in different ways, and the right answer
differs. `src/ja/blocks.py` names each shape from page words, HTTP
status/headers, the redirect chain, fields actually shown and sign-in
bounces: **firewall** and **robot check** (hard — respected, parked for
the candidate, helper-only thereafter), **account restricted** and
**geo** (hard — parked, never pushed), **rate limit** (429, the site's
own `Retry-After` always honoured) and **slow-down/extra verification**
(soft — longer spacing, escalating to helper-only on a repeat),
**empty form** and **redirect loop** (soft — look for the employer's
own application page), **login loop** (parked for the candidate's
sign-in). Wording beside a working form is not a block: a form showing
more than two fields overrides security words in a banner.

Memory is per host in the candidate's folder (`block-memory.json`:
host, kind, counts, timestamps — never page text, answers or
credentials). Repeat blocks space out exponentially; nothing retries
the same way immediately. Memory decays: soft kinds clear on one
success or a quiet month, hard kinds ease after the candidate's own
browser succeeds twice there or a quiet quarter, so a recovered site
is not punished forever. The candidate is told in plain words which
shape stopped Visaly and what happens next; the dashboard summary
carries host, kind, strategy and wait only. The helper mirrors the
taxonomy in `fill.js` and reports `block_kind`; the walker classifies
its errors the same way. No evasion anywhere: no fingerprint
spoofing, no CAPTCHA solving, no proxy or identity rotation.

**Official-route preference**: when a job board blocks or stalls, the
same job on the employer's own ATS (Greenhouse, Lever, Ashby, Workday
and the other known hosts) is usually the calmer route. A switch is
offered only when the link is a known ATS *and* employer and job title
both match the posting — a similar job at another employer, or another
role at the same employer, is refused, and the current page never
counts as its own official route. The candidate is told plainly why
Visaly switched (`applylinks.official_route`).

Proof: `tests/test_blocks.py` (16 tests: every kind from words/status/
chain, Retry-After, working-form guard, strategy escalation, decay,
success easing, memory privacy, official-route match/mismatch).
Limits: classification is wording/signal-based and fixture-proven;
live block rate and real board-to-ATS switches are Bits 11/12 proof.

## Anti-block resilience, part 3: natural interaction, network resilience (Muse Visaly Bit 21)

Legitimate natural interaction only (`src/ja/interact.py`): the walker
scrolls a control into view and hovers/focuses it before pressing or
typing, the way a person reaches a box; short answers type at a
plausible cadence (a few hundred milliseconds per field at most, so
quick fields stay quick), long written answers are set in one go as a
paste would be. Page-settle waits stay event-driven (Bit 5). The
helper, already in the candidate's own browser, only gained
scroll-into-view before writing. No fingerprint spoofing, no CAPTCHA
evasion, no proxy or identity rotation.

Network: navigation retries transient connection failures a bounded
number of times with exponential backoff; a 429/503 answer stops at
once and its `Retry-After` is honoured through Bit 20 spacing, never
retried through; DNS and TLS failures park in plain words without
retry; a dropped connection parks with answers kept and the fill
session resumes. The walker remains sequential (Bit 19 pacing, one
form per host) and browser caching is left to the browser.

Proof: `tests/test_interact.py` (interaction sequence, typing
cadence bounds, transient retry, Retry-After, DNS/TLS parking) plus
the bench/zoo render gate for timing and correctness. Limits: cadence
and retry shapes are fixture-proven; live block rate is Bits 11/12.

## Helper survival: SPA routes, tab crash, page replaced (Muse Visaly Bit 22)

The helper in the candidate's browser no longer dies with the first page
load. The loader puts the agent into a page on a full load **and** on an
in-page (SPA) route change, which never reaches "complete" again; the
agent is one per page however often it is injected — a duplicate
injection only wakes it to look at the new route, single-flight, so a
form is never filled twice over the candidate's edits. `popstate`,
`hashchange`, back/forward-cache restores (`pageshow` persisted),
visibility returns and iframe navigations all re-check idempotently.

The fill's later-rounds watcher is now a survival watcher: a step the
candidate moves to, boxes the page redraws empty, and a body the page
replaces wholesale (card included) are all recovered — replaced boxes
are refilled with the candidate's own edited words first, else the
saved answer; a box they deliberately cleared, and a box still holding
their edit, are never touched. Their edits are kept with the
application at once (session + `answers.json`, debounced), so a tab
crash or reload refills their words, never the stale prepared ones; an
unchanged prepared answer is never banked as their own. A form whose
tab crashed mid-fill, was parked with boxes left, or was filled and
reloaded before submitting is offered again from its durable session;
the owning tab reclaims its claim immediately, a duplicate tab is
refused while the lease lives, and another tab's heartbeat never
extends a lease it does not hold. Route stops and expired sessions
never resume.

Disconnect is honest: the watcher heartbeats the session each minute;
two silences replace the card with a plain not-connected error (never
green), and reconnecting restores the previous card and resumes. The
agent retries a silent Visaly with bounded backoff and re-sends a lost
fill report rather than filling again. Watches are bounded (four hours
for the fill watcher with a slowing heartbeat, a day for the receipt
watch, half an hour for an unrelated page) and clean up their
observers, listeners and timers, pruning detached elements, so a
long-lived tab holds little.

Proof: `tests/test_helper_survival.py` (owner claim/reclaim, heartbeat
ownership, resumable states, candidate-edit persistence, code
contracts) plus real-Chromium fixtures in `tests/test_filler.py`: SPA
step with redrawn boxes, replaced body with card restore, reload with
the candidate's edit, duplicate route injection, and a form arriving
by iframe navigation. Limits: a real tab crash and back/forward-cache
restore are simulated by reload/route fixtures here; live proof is
Bits 11/12.

## Self-healing selectors with rollback (Muse Visaly Bit 23)

A learned operator recipe is keyed by its control kit's structure hash, so a
site redesign — a wrapper added, class families renamed, options reordered —
used to stop it matching and send the box back to the AI or the candidate.
Recipes now carry an identity (label, role/type, kind, section, neighbouring
labels — words that name the question, never an answer) and node
descriptors. When the exact kit misses, the helper re-finds the control by
that identity, remaps the recipe's steps onto the redesigned nodes, and runs
only on a confident (≥0.78), unambiguous (margin ≥0.08) match; the existing
read-back verifies the fill. Duplicate labels, weak matches and lost
controls park with plain words on the card. Sensitive, payment, signature,
declaration, credential and upload boxes never heal.

A verified heal is written as a new recipe version under the new kit, the
previous version kept in history and the old entry superseded. A healed
version that fails before proving itself in a normal run rolls back to the
previous version, quarantined and parked; manual rollback restores the same
way. Proof: `tests/test_heal.py` — redesign benchmark (wrapper added, label
reworded, neighbours moved) repairs 3/3 healable cases with **zero false
heals**; duplicate, role-changed, sensitive and gone cases all park.
Limits: fixture-proven; live redesigns are Bits 11/12 evidence.

## Downloads/print, clipboard and autofill conflicts (Muse Visaly Bit 24)

Confirmation, offer and application-copy downloads are captured into the
candidate's own `documents/` folder under a safe name (`src/ja/downloads.py`):
known document types only, 25 MB cap, magic-byte check where the format has
a signature, owner-only permissions, never overwriting a different file,
and never executed or opened by Visaly. Executables, archives, HTML and
unknown types are refused and parked in plain words; a failed download
parks plainly and never changes the application outcome. Where no
download control works, a print-to-PDF review/confirmation copy is saved
the same way where the browser allows it.

A paste is the candidate's own answer: the helper remembers it as a
candidate edit and later rounds refill the candidate's words, never over
them. Visaly never writes the clipboard itself; a copyable summary is
built for the candidate's own copy action and never contains passwords
or codes. Values already in a box are judged by source and timing: the
candidate's paste/typing (trusted events) and values appearing after
Visaly first saw the box (browser autofill, CV parse) are never
overwritten by a differing planned answer; they keep unknown provenance
(`browser-autofill`) and the pre-submit trust check flags them "already
in the box — check it". A value the page itself pre-filled before Visaly
first handled the box is stale portal data, not the candidate's: the
planned answer corrects it (the `kit-native` zoo fixture held 4/6 —
wrong Email/Current employer kept — until this distinction landed;
written drafts keep the protection, as a saved draft is the
candidate's own words). Password-manager
and browser-autofill overlays are never interacted with: no credential
surface is clicked, read or dismissed. Proof: `tests/test_downloads.py`
plus a real-Chromium download/print fixture. Limits: helper-path
downloads in the candidate's own browser remain theirs to press; live
confirmation pages are Bits 11/12 evidence.

## Chaos and soak (Bit 26)

`ja forms chaos --soak 50` runs the deterministic chaos subset —
browser killed mid-fill, duplicate resume triggers, app restart,
network drop, hanging AI, locked/corrupt database, disk full,
long-session cleanup — on throwaway folders with a fictional
candidate, then a back-to-back form soak reporting wall time and
peak memory. Nothing is submitted and real candidate data is never
touched. A longer run on your computer: `ja forms chaos --soak 500
--out chaos-report.md`. A disk-full save parks in plain words and
leaves no partial file.

## Browser extension packaging (Bits 29-30)

The helper is packaged as a Chrome MV3 extension in `extension/`, so it
can live in the candidate's own Chrome — their profile, sign-ins and
cookies — instead of only in Visaly's test browser. The service worker is
a relay/injector only: it talks to Visaly on this computer
(`127.0.0.1`, paired port + code from `ja forms extension-pairing`),
relays only allowlisted filler paths, and injects the bundled
fill.js/agent.js. Those files are copied from `src/ja/web/` by
`extension/build.py` with a hash stamp; tests fail on drift. Permissions
are minimal: `activeTab`/`scripting`/`storage`/`sidePanel`, standing host
access to `127.0.0.1` only, employer-site access and `tabs` as optional
grants the candidate chooses. Without a grant, filling is one explicit
"Fill this tab" click; with it, forms fill as they load. No remote code,
CSP `script-src 'self'`, popup status, options pairing, side panel
reused. The server accepts the `extension` home under the same pairing
token. Unpacked install, Web Store checklist and Firefox/Safari port
notes: `extension/README.md`. Proof: `tests/test_extension.py` (manifest
and permission audit, localhost-only relay, bundle freshness, zip
contents, real-Chromium unpacked load). Limits: not yet published to the
Web Store; live filling from the candidate's own Chrome is Bits 11/12
evidence.

Bit 30 makes the granted flow the presented default without moving the
trust boundary: first install opens onboarding (pair, then the
recommended employer-site + tab-titles grant — Chrome requires the
candidate to grant it, so the extension asks and says so plainly);
granted/partial-https/partial-tabs/declined/revoked are detected and
shown in popup and options, granting injects into already-open forms,
revoking stops auto-fill at once, and declining keeps the activeTab
"Fill this tab" fallback. Robustness: pairing/onboarding persist in
`storage.local` across worker/browser restarts and extension updates
(update re-injects open granted forms, never reopens onboarding);
injection retries are bounded with backoff for navigation/SPA/frame
replacement, duplicate injection is guarded, CSP/restricted failures
are said plainly and logged; localhost down/wrong-code/answering are
distinguished with bounded reconnect; `ja forms extension-pairing
--rotate` kills the old pairing code for re-pairing; claims work
across windows; the error log is local-only, capped, redacted, with
no answers and no telemetry. Shared state logic lives in
`extension/core.js`, exercised by `tests/extension_harness.js`.
Wrapper assessment (Tauri/Electron/PWA vs localhost + extension) is in
`extension/README.md`: stay as-is; Tauri is only a Bit 31 candidate if
live proof shows install/update friction is the blocker.

## Bundled form database (Bit 33)

Every user starts with the same form-structure knowledge, on Mac and
Windows alike: `src/ja/form_database.json` ships in the package and
imports on first run (and when a release carries a newer database
version) into the candidate's learning record as `bundled` lessons —
question wordings as hashes mapped to safe kinds, canonical control-kit
drivers, generated reproducibly from the taxonomy, catalogue and zoo by
`scripts/build_form_database.py`. No answers or personal data are in it;
it is checksum-verified before import, subject to decay and quarantine,
never re-exported, and the candidate's own verified learning always
stands over it. `ja forms form-database status|update|opt-out|opt-in`
controls it; opting out deletes the bundled lessons.

## Minimal questions, safe inference (Bit 34)

Onboarding asks only what cannot be worked out. From facts the candidate
states — citizenships, country of residence, permits (with expiry), "no
visa or work permit anywhere else", optional gender/religion, per-country
driving licences — `ja.infer` derives nationality and a per-country
work-authorisation/sponsorship matrix, each with plain-words reasoning,
confidence and `inferred` provenance in screening and the trust check.
Sensitive, legal and diversity inferences need one-tap confirmation before
first use. Nothing is inferred from a name or photo; ethnicity, disability,
veteran status and convictions are asked (with "prefer not to say"), never
inferred; licences are asked per relevant country. Corrections recompute
dependents and retract stale confirmations; overrides win permanently.
`ja infer status|record|confirm|override`, `/api/setup/inference`, and
simple cards on the set-up page.

## Survival reporting (Bit 62)

A later step filled by the survival watcher (the candidate pressed Next;
no fresh fill command) is reported to Visaly through
`POST /api/filler/survival` and merged by the same `record_result` path
as an explicit fill (Bit 61 union): filled labels union, parked labels
drop once filled, attached/needs-CV/declaration/validation facts merge
across steps instead of being erased by a step without them. Label
level only — never answer words, never a declaration/signature/
assessment as filled (filtered in fill.js and again server-side).
Reports are deduped in the page; if Visaly is unreachable the outcome
queues merged and retries with backoff on watcher ticks, bounded at 30
tries, and filling never waits on it. Build bit62-1. Proof:
`tests/test_helper_survival.py` (multi-step survival into session/trust,
idempotent repeats, candidate-only filtering, unknown app/token
refused) plus the bench/zoo/render/extension gates. Limits: fixture/
Chromium proof; the candidate's live multi-step retest is still owed.
