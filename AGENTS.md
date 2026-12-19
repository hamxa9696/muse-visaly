# Visaly (with the Rolecraft skill)

This repository is **one product**: the Visaly app, the Rolecraft skill for Claude Code and
Codex, and the engine (`ja`) both use. One installer sets up all three. Never install the skill
on its own, never copy `skill/` somewhere by hand, and never run the app from a second copy.

## If you were asked to install or run this for a user

**First read [docs/SETUP-FOR-AGENTS.md](docs/SETUP-FOR-AGENTS.md)** — you do
every technical step yourself; the person only clicks Yes/Allow, signs in,
or copies ready-made words back to you (`ja setup-guide status|prompt|done`
tracks the plain-words steps). Then follow these steps in order; stop and
tell the user at any step marked *user*.

1. **Check the basics.** Windows: nothing to check; the installer installs what is missing
   (step 4). Mac/Linux: `python3 --version` (3.11 or newer) and `git --version`; if one is
   missing, tell the user what to install, pointing to [docs/INSTALL.md](docs/INSTALL.md).
2. **Get the code.** If you are not already in a clone of this repository, clone it to
   `~/Visaly` (Windows: `%USERPROFILE%\Visaly`). Never clone into `~/job-apply-data`.
3. **Already installed?** If `~/.local/bin/ja` or `~/.local/bin/visaly` (Windows:
   `%USERPROFILE%\.local\bin\ja.cmd`) exists and points into another folder, Visaly is already
   installed there: use that copy (`git pull` and its installer there) instead of installing a
   second one, and tell the user.
4. **Install.** Mac/Linux: `./install.sh`. Windows: `powershell -ExecutionPolicy Bypass -File
   .\install.ps1` and nothing else: it installs Python (winget) when it is missing, Visaly,
   the browser part and the writer you run on (Claude Code is told by `CLAUDECODE`, Codex by
   its `CODEX_*` variables; pass `-Writer codex|claude|both|none` only when the user wants
   another), opens the writer's sign-in in a window of its own when it is not signed in, and
   starts Visaly. On a PC with no copy yet, `bootstrap.ps1` also gets Git and the code. It
   takes several minutes (Chromium is ~150 MB): run it in the background or with a long
   timeout, and with network access (Codex: outside its sandbox). It also links the Rolecraft
   skill into Claude Code and Codex. It must end with "installed"; if it fails, show the user
   the last lines and the matching row of the troubleshooting table in docs/INSTALL.md.
5. **Writer (*user* for sign-in).** Visaly writes through the user's own `claude` or `codex`
   CLI. The installer ends with the writer check; run it again any time with
   `.venv/bin/python -m ja.writer_check` (Windows: `.venv\Scripts\python -m ja.writer_check`).
   It finds each CLI (also the copy inside the Claude desktop app), says whether it is signed
   in, and prints the exact install or sign-in line for this system; exit 3 means none is
   ready. On Mac/Linux, ask the user before installing either one (Windows: step 4 did it).
   Sign-in is the user's: ask them to run `claude auth login`, or `codex login` (on Windows
   the installer already opened that window). Never ask for, read or type a password, token or
   API key. Visaly's Writer step shows the same steps and a free local backup writer.
6. **Start the app.** Run `~/.local/bin/visaly` in the background (Windows: the installer
   already started it, unless `-NoStart`; next time the Visaly desktop shortcut, or `visaly`)
   and tell the user to open <http://127.0.0.1:8765>. First-time
   set-up happens in the app (*user*: their name, documents, goals, consent).
7. Report what you did in plain words: where it is installed, how to start it next time
   (`visaly`), and how to talk to it from chat (`/rolecraft` or `$rolecraft`).

## If the user asks you to apply for jobs, find jobs or report

Use the Rolecraft skill: follow [skill/SKILL.md](skill/SKILL.md). Run `ja` commands; don't
draft CVs or letters by hand. Exit 6 / `"status": "needs_session"` means you do the model work
described in the prompt files; exit 7 / `"status": "busy"` means another run is going: wait.
Candidate data stays in `~/job-apply-data`; never commit it, never handle passwords, never get
past CAPTCHAs or robot checks, and stop for sign-ins.

## Developing

From a checkout, `PYTHONPATH=src python3 -m ja` is the same as the installed `ja`. Use Python
3.11 or later, a separate data folder for tests (`JA_DATA_HOME`), and a second port
(`VISALY_PORT`) to run a test copy of the app beside a user's own. Don't restart a user's
running Visaly while it has queued or running tasks. The current contracts and phase schedule
are in [the execution plan](docs/EXECUTION-PLAN.md); [docs/README.md](docs/README.md) lists the
other design notes. The development profiles under `skill/standards/` support the offline
benchmark.

## Every user, every computer

Visaly is used by many job seekers, each on their own computer (Mac or Windows PC, 8 GB of memory
or more), run locally; there is no server deployment. So:

- **Anything built for the Mac is built for Windows in the same change.** A Mac-only tool
  (osascript, the Mail app, Keychain, launchd, Finder, `open`, `ps`, `memory_pressure`) gets a
  Windows path (Credential Manager, Task Scheduler, File Explorer, PowerShell, SMTP/IMAP with
  the candidate's own app password), or a clear message when there is none. Linux follows where
  it is cheap. Put system differences in `src/ja/desktop.py` and `src/ja/keystore.py`, and
  import Unix-only modules (`fcntl`, `termios`, `pwd`) inside the function that needs them.
- **Test both.** Each Windows branch gets a test in `tests/test_windows.py` with
  `sys.platform` patched; the import check there must stay green. List what still needs a real
  Windows PC in `docs/WINDOWS.md`. Fixing Visaly on a Windows PC: start with
  [docs/WINDOWS-PARITY.md](docs/WINDOWS-PARITY.md).
- **Words the candidate reads** say "your computer", "its folder", "your mailbox", not "Mac",
  "Finder" or "Keychain", unless the text is shown only on that system.
- **Nothing about one candidate in the code.** Names, employers and cities in prompts, examples
  and defaults are neutral (e.g. "Northwind Ltd"); everything personal comes from the
  candidate's own onboarding data under `~/job-apply-data`.
- Text files are read and written as UTF-8 (`encoding="utf-8"`), never the system default.


## Proof-first (Bit 79)

A mock can cover branches; only the real thing closes a claim.
Compiler claims need the compiler, browser claims a browser,
installer claims the installer on that platform. Classify changes
with `scripts/proof_gate.py`; a proof that cannot run here is
UNPROVEN until its CI platform job covers it — never claim it
locally. No silent fallback. Bit closure criteria and the
live-only list are in [docs/PROOF-FIRST.md](docs/PROOF-FIRST.md).
