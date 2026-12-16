# Muse Visaly

This is the **Muse working repo** for Visaly upgrades.

- It is a complete, standalone copy of `hamxa9696/visaly` — app, Rolecraft
  skill, engine, installers (Mac/Windows), web assets, docs, standards and
  tests — so it can be cloned, installed and run exactly like the original.
- The original repo, `hamxa9696/visaly`, is Claude's work and remains
  completely untouched by Muse; it is worked on elsewhere.
- **Only Muse makes changes in this repo**, at the user's direction.
- Purpose: further upgrade Visaly here (starting with smarter, more robust
  form filling) and compare the quality of fixes against the original repo.
- Base: original `main` at
  `ad76327d019501492361de8b6a031e5d67238ca6` (2026-12-16), plus Muse's
  form-filling robustness fixes, merged with no conflicts. Upstream sync
  2026-12-16: original main `48b74a1f` (four commits: framed editors /
  honorific Title / fill-the-rest, later pages, firewall wording, decline
  with a reason) adopted with muse-visaly guardrails — see the plan doc.
  Upstream sync 2026-12-17: original main `086fca6e` (three commits:
  60-character upload names + upload log, closed-job decline / later pages
  on the employer's site only / phone country codes, batches by country or
  region) adopted the same way. Upstream sync 2026-12-17: original main
  `c39693a7` (one commit: receipts describing the interview process are
  not interview calls and earlier misreads are put right each inbox
  check; "today" counted by the candidate's own clock; Sent-page numbers
  explained) adopted the same way.
- Audit and changes: `docs/MUSE-VISALY-AUDIT-AND-CHANGES.md`.

Install and run it the same way as the original (see `README.md` and
`docs/INSTALL.md`); the clone/bootstrap references in this repo point at
`hamxa9696/muse-visaly`. If comparing both versions on one computer, install
this one in a separate folder and use a separate data folder/port, so the
two never share state.
