# Live proof: testing muse-visaly on real forms, safely (Bit 11)

Bits 1–10 are proven on fixture forms. This pack proves them on **real**
forms, on your Mac, one form at a time, **without submitting anything**
and **without touching your existing Visaly install or your real data**.

Read one step, do that step, then move on. Nothing here needs a password
given to Visaly or to Muse: you sign in to job sites yourself, exactly as
now. Visaly never presses Submit, and during proof runs neither do you —
unless you personally decide a filled form is one you want to send (see
Step 8 for what that means).

## The safe shape of this test (why it cannot break your setup)

- Your current Visaly stays installed exactly as it is. The installer
  refuses to install a second copy over it, and we will not ask it to.
- muse-visaly runs as a **test copy** in its own folder (`~/Visaly-muse`),
  on its own port (8766, not 8765), with a **copy** of your data
  (`~/job-apply-data-muse-test`). Your real `~/job-apply-data` is never
  opened by the test copy.
- This matters because muse-visaly upgrades the database format as it
  opens it. On the copy that is fine. On your real data it would mean
  your current Visaly could no longer read it — so we never point the
  test copy at the real folder.
- Rollback is therefore trivial: stop the test copy, delete its two
  folders, and your setup is exactly as before (Step 11).

## Step 1 — Back up, and note what you have now

In Terminal, one line at a time:

```bash
ls -l ~/.local/bin/ja ~/.local/bin/visaly
```

This shows where your current Visaly lives (the arrows point into its
folder). Note it down; do not change anything there.

```bash
ditto -c -k --keepParent ~/job-apply-data ~/Desktop/job-apply-data-backup.zip
```

Wait for it to finish. That zip is your untouched backup. Do not open
your real data folder and move things around by hand.

## Step 2 — Get muse-visaly into its own folder

```bash
git clone https://github.com/hamxa9696/muse-visaly.git ~/Visaly-muse
cd ~/Visaly-muse
git log --oneline -1
```

The repo is private, so Git may ask you to sign in to GitHub in your
browser — that sign-in is yours; never paste a token or password into
chat. The last line shows the exact version you are testing; send that
line back with your results (Step 10) so the evidence ties to a commit.

**Do not run `./install.sh` in this folder.** That is for making
muse-visaly your one installed copy later (see "Switching for real",
below). For proof we build only its private environment:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e ".[render,web]"
.venv/bin/python -m playwright install chromium
```

This takes a few minutes and about 150 MB for the browser. On an 8 GB
Mac, close heavy apps first (extra Chrome windows, Claude/Codex sessions
you are not using, video tools) and let it finish.

## Step 3 — Copy your data for the test copy

```bash
cp -R ~/job-apply-data ~/job-apply-data-muse-test
```

From now on, every test command names that copy explicitly. If a command
below does not mention `job-apply-data-muse-test`, do not run it.

## Step 4 — Preflight checks (five minutes, worth it)

```bash
cd ~/Visaly-muse
JA_DATA_HOME="$HOME/job-apply-data-muse-test" .venv/bin/ja doctor --render
.venv/bin/python -m ja.writer_check
PYTHONPATH=src .venv/bin/python -m unittest tests.test_liveproof -q
```

- `doctor` should report your Python, the test data folder, and render
  ready. If it names the real `~/job-apply-data`, stop and tell Muse.
- `writer_check` should find your signed-in Claude Code or Codex. If it
  says none is ready, sign in the usual way (`claude`, then `/login`, or
  `codex login`) — Visaly never asks for the password itself.
- The live-proof tests should end in `OK`. (The full suite and the
  browser bench already ran before this pack was sent; running them on
  an 8 GB Mac is optional and slow. If you want the bench:
  `JA_TEST_RENDER=1 PYTHONPATH=src .venv/bin/python -m unittest tests.test_bench tests.test_zoo -q`.)

## Step 5 — Start the test copy

Close your normal Visaly first (its terminal window, `Ctrl+C`) so the
two never compete for memory, then:

```bash
cd ~/Visaly-muse
JA_DATA_HOME="$HOME/job-apply-data-muse-test" VISALY_PORT=8766 .venv/bin/visaly
```

Open <http://127.0.0.1:8766> in your browser. It should look like your
Visaly with your profile already there (it is the copy). Keep this
terminal open while you test; `Ctrl+C` stops the test copy. Your normal
Visaly at 8765 is untouched and can be restarted any time.

Memory tips for the whole session: one form at a time, few browser tabs,
heavy apps closed. If the Mac feels slow, that is itself evidence —
record the run with failure category `slow` (Step 7).

## Step 6 — Choose five forms

Use jobs you genuinely want, or draft-only forms you are content to
leave unsubmitted. Never invent a fake application to a real employer
just for testing, and never submit during proof (Step 8).

| # | Form to find | Bit it proves | Watch especially |
|---|---|---|---|
| 1 | Simple Greenhouse or Lever form | general / bit10 | Card says filled only when it truly is; every box accounted for |
| 2 | Login-gated portal (sign in yourself; try closing the tab and coming back later) | bit1 | Waiting-for-login wording; resumes by itself after you sign in, nothing re-asked |
| 3 | Workday or other multi-step form | bit7 | Step x of y; Next/Back without losing answers; review page checked |
| 4 | Dropdown-heavy form (searchable lists, country/phone, datepickers) | bit3/bit4 | Right choices picked; wrong ones easy to spot and count |
| 5 | Cookie-wall / overlay-heavy site | bit6 | Banner declined or left alone correctly; form still reached; no consent given for you |

If you cannot find one type among jobs you want, skip it and say so —
four honest runs beat five forced ones. More runs are welcome; five is
the minimum for Bit 12 planning.

## Step 7 — For each form: fill, observe, record

1. Open the job in the test copy (8766) and let Visaly fill it, the way
   you normally would. Sign in yourself if asked. Complete any robot
   check yourself. **Do not press Submit.**
2. Read the card. Does its status match reality (filled — check /
   left for you / waiting for login / route stop)? Note any lie.
3. Check every filled answer. Count how many you had to **correct**
   (wrong value or wrong choice). Fix them in the form as you normally
   would, but remember the count.
4. Note anything parked: was the reason plain and true? Anything missed
   silently — a required box neither filled nor mentioned? That is the
   most important failure of all; note it.
5. Note stalls: long waits, loops, a step that never finished.
6. Record the run. In a second terminal:

```bash
cd ~/Visaly-muse
JA_DATA_HOME="$HOME/job-apply-data-muse-test" .venv/bin/ja forms live-proof record --latest --feature bit7 --wrong 1
```

   - `--latest` derives the site, system, outcome and field counts from
     the run you just watched. Change `--feature` to the bit from the
     table (or `general`), and `--wrong` to your correction count
     (`--wrong 0` if none).
   - If something went wrong, add one failure category (table below),
     e.g. `--failure driver`. If it was clean, leave it off.
   - If Visaly never reached a form (already applied, posting closed,
     email-only), there may be no session to derive from. Record it by
     hand, site only, never the full link:

```bash
JA_DATA_HOME="$HOME/job-apply-data-muse-test" .venv/bin/ja forms live-proof record --host boards.greenhouse.io --feature general --outcome route-stop --failure other --found 0 --filled 0 --parked 0
```

7. If a run failed in a way worth fixing, capture its structure (this is
   what turns the failure into a permanent test). No answers and no
   employer wording are in this file — open it and check before sending:

```bash
JA_DATA_HOME="$HOME/job-apply-data-muse-test" .venv/bin/ja forms live-proof snapshot --latest --failure driver --out ~/Desktop/live-proof-snapshot-1.json
```

   Number each snapshot file (`-1`, `-2`, …) and use the same failure
   category as the record.

### Failure categories (pick where it first went wrong)

| Category | Plain meaning |
|---|---|
| `login` | Sign-in, SSO, code, account creation, session expiry or wrong account blocked the form |
| `consent` | Cookie/consent banner blocked or covered the form |
| `overlay` | Chat/newsletter/survey/app prompt blocked the form or Apply |
| `discovery` | Form, Apply route or a control was missed, unread or uninspectable |
| `driver` | Control found but could not be operated (dropdown, date, upload, editor) |
| `understanding` | Question read but wrong/no answer matched |
| `validation` | Form refused a filled answer (format, required, dependent choice) |
| `review` | Review step disagreed, or a later step went stale |
| `vision` | Vision rescue failed, was unavailable, or picked the wrong thing |
| `slow` | Portal too slow, timed out, or stalled |
| `other` | Something else; the snapshot carries the structure |

## Step 8 — About submitting

During proof: **do not submit**. Leave each form filled-but-unsent, or
close it. The test copy's records are a copy, so a job submitted from
here would not appear in your real Visaly's history — one more reason
to wait. If a form is for a job you truly want and the fill is perfect,
the honest path is: finish the proof, send the evidence, and submit
that job from your real Visaly (or after switching, below) so your
records stay true. If you do press Submit yourself, say so plainly in
your report; Visaly itself never does.

## Step 9 — Export the scorecard

```bash
cd ~/Visaly-muse
JA_DATA_HOME="$HOME/job-apply-data-muse-test" .venv/bin/ja forms live-proof list
JA_DATA_HOME="$HOME/job-apply-data-muse-test" .venv/bin/ja forms live-proof export ~/Desktop/visaly-live-proof-scorecard.md
```

Open `~/Desktop/visaly-live-proof-scorecard.md` and read it. It should
contain only dates, site names, systems, counts, times and failure
categories — no answers, no names, no links. If you see anything
personal, do not send it; tell Muse instead.

## Step 10 — Exactly what to send back

1. `visaly-live-proof-scorecard.md` (the export).
2. Any `live-proof-snapshot-*.json` files.
3. The `git log --oneline -1` line from Step 2 (which version you ran).
4. Five short lines, one per form, in your own words: form type, card
   truthful or not, corrections you made, anything missed or scary,
   submitted or not. Plain words beat detail here.
5. Anything that felt slow on the 8 GB Mac, and roughly when.

Never send: passwords or codes, your `job-apply-data` folder or its
backup zip, full form links (they can carry tokens), or screenshots
showing your answers. A screenshot of the card's wording only, with
answers cropped out, is fine if the wording is the issue.

That evidence is Bit 11's completion gate and Bit 12's work list:
failures become zoo fixtures from the snapshots, then hardening follows
the categories that actually occurred.

## Step 11 — Rollback (back to exactly before)

1. Stop the test copy (`Ctrl+C` in its terminal).
2. In Finder, move `~/Visaly-muse` and `~/job-apply-data-muse-test` to
   the Trash. (Keep the Desktop scorecard/snapshots until Muse confirms
   receipt.)
3. Start your normal Visaly as usual and open <http://127.0.0.1:8765>.
   It was never modified; your real data was never opened by the test
   copy. The backup zip can be deleted once you are satisfied.

## Switching for real (only after proof, only if you decide)

Making muse-visaly your one installed copy is a separate, deliberate
step — not part of proof. Plainly: it replaces your current install,
and because muse-visaly upgrades the database format, going back means
restoring the Step 1 backup. The safe order is: fresh backup zip →
`./uninstall.sh` in the old copy's folder (keeps your data) →
`./install.sh` in `~/Visaly-muse` → start Visaly and check your profile
and applications are all there. Rollback: uninstall muse-visaly,
reinstall the old copy, restore `~/job-apply-data` from the backup zip
before starting it. Ask Muse to walk this with you when the time comes;
do not improvise it mid-proof.

## Windows parity

The same proof works on Windows with the same commands, translated:
test folder `%USERPROFILE%\Visaly-muse`, data copy
`%USERPROFILE%\job-apply-data-muse-test`, environment set with
`$env:JA_DATA_HOME = "$env:USERPROFILE\job-apply-data-muse-test"` and
`$env:VISALY_PORT = "8766"` in PowerShell, and `.venv\Scripts\ja` /
`.venv\Scripts\visaly` instead of `.venv/bin/...`. Do not run
`install.ps1` for the test copy; it is only for switching the one
installed copy, exactly as on Mac. The scorecard, snapshot and fixture
commands are identical, and the files they make are the same format.

## Bit85 preparation note (2026-12-21)

Prepared, not run: the five-form proof above is unchanged and still
needs the owner's machines and Chrome. Before starting, update to
bit86-1 and reload the extension until its pill reads bit86-1.
Record per form: fill time separate from set-up, fields
total/filled/parked, documents attached, diagnostic code if any,
and stop at the first failure with a screenshot. Never submit during
proof, never share passwords/codes or the data folder. Results close
Bit 11 only as live evidence; Bit 12 hardening follows from failures.
Until then both bits are UNPROVEN.
