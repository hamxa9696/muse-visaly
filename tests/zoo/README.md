# The form zoo (Muse Visaly Bit 3)

Proof, per control kit and per ATS shape, that the worker finds every
control, fills it (verified by reading the page's own state back) or parks
it with a reason, and never presses Submit.

## What is here

- `manifest.json` — the index. One entry per fixture: `id`, `kind`
  (`kit` or `ats`), `name`, `file`, the expected `controls` (labels, in
  order, duplicates kept), and where needed `parked` labels,
  `candidate_click` (a button the candidate presses mid-test, e.g. Next or
  Add another), `candidate_answers`, `after_controls`, and `steps` for a
  multi-step shape.
- `fixtures/*.html` — one page per kit/ATS. Each carries an embedded
  `expect` JSON block: `answers` (what Visaly is given; `null` for a file
  it attaches itself), `read` (what the page's own state must hold
  afterwards), and `parked` where a control must be left for the candidate
  (the signature pad).
- `zoo.js` — shared builders (`zooText`, `zooCombo`, `zooListButton`,
  `zooSelect2`, `zooNativeSelect`, `zooChoices`, `zooCalendar`,
  `zooSegmentedDate`, `zooIntlTel`, `zooRich`, `zooUpload`,
  `zooSignature`, `zooSlider`, …) that reproduce each kit's *behaviour*:
  portalled listboxes, typed text cleared on blur, async options arriving
  late, virtualised windows, grouped/disabled options, multi-select chips,
  clear/replace of an existing value, calendar popups (readonly and typed,
  DMY and MDY), segmented dates, intl-tel country search, keystroke masks,
  dropzones whose parse-prefill overwrites a filled box, conditional
  fields, add-another blocks, duplicate labels.

Fixtures are vanilla JS on purpose: no CDN, no vendored framework, nothing
fetched in tests, same on Mac and Windows, and the driver — not a library
version — is what is under test. ATS shapes are structural/behavioural
reproductions from known patterns; no employer page was scraped or copied,
and the only profile is fictional (Alex Rivera).

## The gate

`tests/test_zoo.py`:

- Static manifest tests run everywhere: every required kit and ATS has a
  fixture, manifest and files agree, nothing external is fetched, expected
  reads/parked are a subset of the manifest controls, and the zoo stays
  meaningful (≥20 fixtures, ≥110 controls).
- Browser tests run under the existing render gating
  (`JA_TEST_RENDER=1`, as the bench) in real Chromium, through the same
  helper harness as `test_filler.py`. Per fixture: the Bit 2 ledger
  inventory finds 100% of the expected controls (duplicates counted), each
  expected value is read back from page state, parked controls are
  dispositioned parked/uninspectable and a required one blocks the filled
  verdict, and the page title never becomes SENT.

Run one fixture while iterating: `ZOO_ONLY=kit-mui,ats-workday` plus
`ZOO_DEBUG=1` for the ledger/note dump.

## Adding a fixture

1. Write `fixtures/<id>.html` with the `expect` block and builder calls
   (add a builder to `zoo.js` if a new behaviour is needed — simulate the
   kit, do not vendor it).
2. Add the manifest entry with every expected control label.
3. Run it. If a kit behaviour fails, fix the driver/filler generally
   (behaviour-based, never fixture-specific) and note the fix in
   `docs/FORM-FILLING.md`.
