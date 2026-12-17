# Release and rollback safety (Bit 28)

## What protects candidate data

- **Backup before every data-format upgrade.** The first time a newer
  Visaly opens older data, it writes a verified copy to
  `backups/profile-v<old>-before-v<new>-<date>.db` in the candidate's
  folder (owner-only, integrity-checked, SHA-256 record beside it)
  *before* changing anything. If the backup cannot be made or does
  not verify, the upgrade refuses and data is unchanged. The newest
  five backups are kept.
- **Upgrades are atomic.** All format changes run in one database
  transaction; an interruption or failure rolls back to the exact
  previous state, and the backup remains as a second way back.
- **Health gate.** `visaly` and `ja release health` refuse a broken
  start with a plain reason: data made by a newer Visaly, a damaged
  data file, missing upgrade or dashboard files, old Python. Nothing
  is changed by a refused start.
- **Version gate.** Older code never opens newer data. The message
  says to update Visaly or restore the pre-upgrade backup.

## Rolling back / downgrading safely

1. Stop Visaly.
2. `ja release backups` — list verified backups.
3. `ja release restore <backup file>` — the backup's checksum and
   integrity are verified first; the current database is kept as a
   `pre-restore` copy, so the restore itself can be undone. A backup
   newer than the running code is refused.
4. Install/check out the older Visaly that matches the restored data
   format, then start it. The health gate confirms the pairing.

Never copy `profile.db` by hand while Visaly is running, and never
delete the `backups/` folder to "fix" an upgrade message.

## Update integrity — what checksums do and do not prove

`ja release manifest --root . --out SHA256SUMS.json` writes SHA-256
checksums for release files; `ja release verify SHA256SUMS.json`
reports missing, changed **and extra** files — a file the manifest
does not list is a difference from the recorded release, not a pass.
Environments (`.venv`), `node_modules`, caches (`__pycache__`,
`.ruff_cache`, `.pytest_cache`, …) and the `SHA256SUMS` file itself
are never release files, on either side. CI generates and verifies this
manifest on every run. This detects corruption and accidental
tampering. It is **not** publisher authentication: there is no
signing-key infrastructure yet, so a manifest from the same source
as the files proves consistency, not origin. Python packages still
install from PyPI by version range (floors and major caps, Bit 27)
without a hash lockfile, and Playwright downloads its Chromium.
Signed releases and a hash-locked dependency set are future work if
Visaly is distributed beyond the candidate's own clone-and-install.

## Release checklist

1. Full test suite green; bench/zoo and extension/filler render
   gates green on Mac and Windows CI (Python 3.11 and 3.12), ruff
   (F + E9) and the web typecheck/bundle-drift gate green.
2. `ja release health` passes on a first-run folder and on a copy of
   real-shaped data at the previous format (backup appears, upgrade
   succeeds, restore returns the previous state).
3. `ja release manifest` generated for the release tree and verified
   from a clean checkout.
4. Plan doc and SECURITY.md residuals updated; no candidate data,
   tokens or local paths in the tree.
5. Upstream `hamxa9696/visaly` untouched unless this is a sync.
