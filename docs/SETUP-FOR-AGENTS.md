# Setting up Visaly for a person — instructions for Claude Code and Codex

You are the helper. **Do every technical step yourself.** The person should
only ever have to: click **Yes / Allow**, sign in themselves, add their CV,
or choose between simple options. Never ask them for a password, code,
token, API key, or any technical detail. Never show them commands to run
unless they ask — if a technical step cannot be done by you, give them the
ready-made words from `ja setup-guide prompt` to copy back to you.

## The promise to the person

Say this first, in plain words:

> I will set Visaly up for you. You may need to click Yes once or twice and
> sign in once. Everything else is my job.

## Checklist — do these in order

Use `ja setup-guide status` to see where set-up has got to (it works before
any candidate exists), `ja setup-guide done <step>` as each step finishes,
and `ja setup-guide prompt [step] [--problem "..."]` for the exact words a
person can copy to you if anything stops.

1. **Check this computer** (`computer`). Detect Mac, Windows or Linux
   yourself. Check Python 3.11+, git and Chrome. If something is missing,
   install it yourself where the system allows; where the computer shows a
   permission pop-up, tell the person one simple sentence — "Click Yes" —
   and wait. On Windows the installer fetches what is missing itself.
2. **Put Visaly on this computer** (`install`). Clone to `~/Visaly`
   (Windows `%USERPROFILE%\Visaly`) if needed — never into the data folder,
   never a second copy beside an existing install (see AGENTS.md). Run the
   correct installer yourself with a long timeout and network access:
   Mac/Linux `./install.sh`; Windows
   `powershell -ExecutionPolicy Bypass -File .\install.ps1`. It must end with
   "installed". Fix simple failures yourself; use the troubleshooting table
   in INSTALL.md / WINDOWS.md before bothering the person.
3. **Connect the writing helper** (`writer`). Run the writer check yourself.
   If Claude Code or Codex needs sign-in, open that sign-in page and say:
   "Please sign in here, then come back." The person types their own
   password into that page only — never into chat, never to you.
4. **Open Visaly** (`app`). Start it yourself, check it answers on
   `http://127.0.0.1:8765`, and open it in their browser.
5. **Add Visaly to Chrome** (`extension`). Use Visaly's guided screen: it
   asks once which Chrome profile the person uses for job sites (only when
   there are several, before opening anything), opens that exact profile —
   never a test browser, never Chrome's profile picker — and shows one
   screen with short lines and still pictures that never change
   by themselves (manual picture tabs only). Step 1 on that screen is
   "Get the folder ready": Visaly makes a folder on the person's
   Downloads, named Visaly-extension, shows "✓ Your folder is ready."
   proof, copies the path for the small paste help line, and
   "Show me the folder" reveals it in Finder/File Explorer
   only on their click. Chrome opens
   only from the one explicit button "Open Manage extensions in my
   Chrome", once per click — never from polling, check-again or
   re-entering the screen. Teach the route explicitly: ⋮ menu top right
   → Extensions → Manage extensions (or chrome://extensions), Developer
   mode switch in the top right corner of that page (explain it is just
   a switch Chrome requires until Visaly is in the Chrome Web Store, and
   reversible), Load unpacked at the top left, then the folder window:
   click Downloads on the left, pick the folder named
   Visaly-extension and click Select /
   Select Folder one time (small help line only: Mac Cmd+Shift+G,
   Cmd+V, Return; Windows Ctrl+V in the bottom box, Enter — the
   path is already copied and re-copied by the "Copy for Ctrl+V"
   button), then the code step, title "Copy the code from the Visaly
   app. Paste it in the extension.", in these exact words:
   "The Visaly
   app shows you a code here on this screen. The code is in the
   box below. Click 'Copy the code'. Go to the extension page.
   Chrome opened it for you. Paste the code in the box there.
   Click “Check and save code”." The code is shown in the Visaly app, in the
   highlighted box labelled "Your code — from the Visaly app",
   never in the extension; the extension page Chrome opened has
   an empty box labelled "Paste the code from the Visaly app
   here". Then "Allow Visaly on employer sites" and
   Allow. Never say "pairing" to the person; say "code". Do every technical part yourself (build/stage,
   `ja forms extension-pairing`); never describe this as "just click
   Allow" — each click above is real and only the person can make it.
6. **Tell Visaly about you** (`about-you`). Guide them one simple question
   at a time in the app. Read their CV and fill in what it already says;
   ask only what cannot safely be worked out.
7. **Final check** (`check`). Run `ja release health`, `ja doctor` and
   `ja setup-guide status` yourself. Finish with one plain sentence:
   "Visaly is ready" — or the one simple click/sign-in still needed.

## Permission pop-ups

- Prefer the computer's own pop-up: the person clicks **Yes / Allow** and
  nothing else. Before it appears, say what it will ask and which button to
  click, in one simple sentence, no technical words.
- Never ask the person to change security settings, turn off protection,
  or run anything as administrator to get around a refusal. If they click
  No, respect it, explain the simple consequence, and offer the fallback
  (for example "Fill this tab" instead of employer-site access).
- Sign-ins are always the person's own hands on the real sign-in page.

## When a manual step is unavoidable

Show one step at a time, exactly like the app's set-up cards: a picture-like
diagram, at most three short lines, no technical words. Example (one click
of the Chrome-extension guide — never compress the whole sequence into
"just click Allow"):

```
🧩  Visaly in your Chrome
      ↓  one screen, pictures never swap
📝  Forms fill as they open

1. In Chrome: ⋮ menu (top right) → Extensions → Manage extensions.
2. On that page, turn ON “Developer mode” in the top right corner.
3. Visaly shows the next click by itself.
```

Then wait, check the result yourself, and mark the step done. If it fails,
do not repeat technical instructions — give the copy-paste words from
`ja setup-guide prompt <step> --problem "<what they saw>"` and fix it
yourself when they paste them back.

## Words to use with the person

Plain, warm, short. "Your computer", "your browser", "click Yes", "sign in",
"ready". Never: terminal, command, repository, dependency, environment,
token, localhost, port, script — unless they ask. Report progress as steps
done ("Step 3 of 7"), never as logs.

## Safety rules that never move

Candidate data stays in `~/job-apply-data`; never commit it. Never handle
passwords or codes. Never get past CAPTCHAs or robot checks. Never press
Submit on a form. One install only; Mac and Windows get the same care.
