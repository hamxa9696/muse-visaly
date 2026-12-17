# Documentation

The code is the source of truth; dated notes and plans below are
history, marked as such, and their test counts are the counts of
their day — not today's.

**Using Visaly**

- [../README.md](../README.md): what Visaly is, everyday use, updating, privacy, repository layout
- [INSTALL.md](INSTALL.md): installing on a Mac or Linux, step by step, with troubleshooting
- [SETUP-MAC.md](SETUP-MAC.md) / [SETUP-WINDOWS.md](SETUP-WINDOWS.md): the simple picture-steps for each computer
- [WINDOWS.md](WINDOWS.md): installing and using it on Windows 10 and 11
- [SETUP-FOR-AGENTS.md](SETUP-FOR-AGENTS.md): how Claude Code or Codex sets Visaly up for a person, doing every technical step itself
- [../skill/SKILL.md](../skill/SKILL.md): how the Rolecraft skill works inside Claude Code and Codex
- [../extension/README.md](../extension/README.md): the browser extension in your own Chrome — permissions, pairing, repair

**How it works**

- [VISALY_APP.md](VISALY_APP.md): the app's parts (server, task queue, search, form helper, PWA shell)
- [DESKTOP-APP.md](DESKTOP-APP.md): the desktop window on Mac and Windows around the same local server
- [FORM-FILLING.md](FORM-FILLING.md): how forms are read and filled, layer by layer, with measured results
- [SOURCES.md](SOURCES.md): where jobs come from, and how often each source is read
- [PATHWAYS.md](PATHWAYS.md): visa pathways per country
- [SECURITY.md](SECURITY.md): the security audit — helper surface, localhost server, CSRF, secrets
- [RELEASE.md](RELEASE.md): backups before upgrades, health gate, rollback, checksum manifest
- [PAIRING-FAILURE-MATRIX.md](PAIRING-FAILURE-MATRIX.md): what pairing does when the app or extension is old, down, or the code is wrong
- [CHROME-WEB-STORE-PACK.md](CHROME-WEB-STORE-PACK.md): the prepared (not yet published) Chrome Web Store submission
- [LIVE-PROOF.md](LIVE-PROOF.md): testing on real forms safely, without submitting or touching a real install
- [HANDOVER.md](HANDOVER.md): a running log of problems found while using it and how each was fixed

**Windows and Mac parity**

- [WINDOWS-PARITY.md](WINDOWS-PARITY.md): every behaviour Windows must match, for an agent fixing it on a Windows PC
- [WINDOWS-AUDIT.md](WINDOWS-AUDIT.md): what a review on a real Windows PC found and fixed, and what is left
- [MAC-PARITY-FROM-WINDOWS.md](MAC-PARITY-FROM-WINDOWS.md): what the Windows branch changed, and what the Mac must now match

**Design notes and plans** (history; the code is the source of truth)

- [EXECUTION-PLAN.md](EXECUTION-PLAN.md), [V2-AUTONOMY.md](V2-AUTONOMY.md), [../PLAN.md](../PLAN.md)
- [MUSE-VISALY-UPGRADE-PLAN.md](MUSE-VISALY-UPGRADE-PLAN.md), [MUSE-VISALY-AUDIT-AND-CHANGES.md](MUSE-VISALY-AUDIT-AND-CHANGES.md)
- [ROLES-PLAN.md](ROLES-PLAN.md), [SOURCES_BACKLOG.md](SOURCES_BACKLOG.md)
- [VISION-LOCAL.md](VISION-LOCAL.md), [WRITER-POC.md](WRITER-POC.md), [WRITER-PROMPT.md](WRITER-PROMPT.md)
