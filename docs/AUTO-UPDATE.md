# Automatic updates (Bit 67)

When new code is pushed to the Visaly repository, the installed
desktop app can pick it up itself — no uninstall, no manual pull,
no reinstall. Your documents, profile, answers and queue stay
exactly as they are.

## How to turn it on

Settings → **Updates** → choose one:

- **Tell me, I click Update** (default): Visaly checks when it opens
  and every few hours while running. When an update is ready, a
  banner appears with **Update now**. Nothing is applied silently.
- **Update automatically on open**: opt-in. When you open Visaly
  and a newer version is ready, it updates itself before starting,
  then opens as usual.
- **Never check**: no update checks at all.

The same card shows the current build, the latest build, when it
last checked, and the proof line from the last update. From a
terminal: `python -m ja.selfupdate status|check|apply` and
`python -m ja.selfupdate mode notify|auto|off`.

## What an update does, in order

1. **Checks the source.** The install must be a git checkout of
   branch `main` whose origin is exactly the Visaly repository
   (`hamxa9696/muse-visaly`, read through your own git sign-in —
   the repo is private). Any other origin or branch refuses.
2. **Never overwrites local changes.** A dirty working tree waits
   and says why. Only a fast-forward is applied; a diverged copy
   refuses. Candidate data lives outside the repo and is never
   touched by the merge.
3. **Backs up first.** Every candidate `profile.db` is copied with
   the SQLite backup API into `update-backups/<time>/` in the data
   folder, with a SHA-256 record.
4. **Applies and proves.** Fast-forward merge, package reinstall
   into the existing venv, Mac app bundle rebuilt, a stale own
   server restarted, and the new build proven by the identity
   answer before success is claimed. The extension folder is
   restaged; reload the extension in Chrome (Manage extensions,
   reload arrow) so its pill shows the new build.
5. **Rolls back on failure.** If installing or proving fails, the
   checkout is put back to the exact previous commit and refreshed
   again. The message says plainly what happened.

Offline or signed-out git is a plain message, never a hang: git
runs with prompts disabled and a timeout, and checkout hooks never
run during fetch/merge.

## Honest limits

- There is no publisher signing yet (see RELEASE.md). Trust comes
  from your own git credentials to the private repository plus the
  origin, branch, clean-tree and fast-forward checks. A signed
  release channel is future work if Visaly is distributed beyond
  your own clone-and-install.
- Automatic apply happens on open, not mid-work: a periodic check
  while Visaly runs only notifies, so an update never restarts the
  server under a running batch. One-click **Update now** is always
  available in the banner and in Settings.
- A copy installed from a zip (no git checkout) cannot self-update;
  Settings says so plainly. Install from the repository once, then
  updates work there.
