# Chrome Web Store listing copy — Visaly form filler

Paste-ready. Distribution: **Unlisted** (only people with the link can
install; it does not appear in store search).

## Name
Visaly form filler

## Short description (132 characters max)
Fills application forms Visaly prepared, in your own Chrome, from Visaly on this computer. It never presses Submit.

## Detailed description
Visaly is a local app on your own computer that prepares job
applications with you. This extension is its hands inside your own
Chrome: when an application form opens, it fills the answers you and
Visaly already agreed, in the browser where you are already signed in.

- Fills forms as they open (only after you grant employer-site access;
  without that grant, filling is one explicit click per tab).
- Talks only to the Visaly app on this computer (127.0.0.1). Nothing
  is sent to any server; there is no account, no telemetry, no ads.
- Never presses Submit. You always check the form and send it
  yourself.
- Passwords, one-time codes and CAPTCHAs are never touched; sign-ins
  and robot checks are left to you, always.
- Requires the Visaly app running on the same computer and a one-time
  pairing code shown by the app.

## Category
Productivity

## Single-purpose statement
Fill application forms that the local Visaly app prepared, in the
user's own Chrome, using answers stored on the user's computer.

## Permission justifications (paste per permission)
- activeTab: fill the one tab the user clicked "Fill this tab" on.
- scripting: insert the bundled form-filling helper into that tab (or
  into employer-site tabs the user granted). No remote code is loaded.
- storage: remember the pairing (local port + code) and which tab
  holds which application, on this computer only.
- sidePanel: show the Visaly panel beside the form.
- host http://127.0.0.1/*: talk to the Visaly app on this computer.
  The only standing host access.
- optional hosts https://*/* and http://*/*: only if the user grants
  it, auto-fill employer forms as they load. Revocable any time;
  without it, filling is one explicit click per tab.
- optional tabs: only if granted, show which tab holds which form in
  the panel.
