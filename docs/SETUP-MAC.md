# Set up Visaly on your Mac

> Easiest way: give this project to Claude Code or Codex and say
> "Set up Visaly for me." They do every technical step themselves and
> only ask you to click Yes or sign in. See [SETUP-FOR-AGENTS.md](SETUP-FOR-AGENTS.md).
> On the other computer, see [SETUP-WINDOWS.md](SETUP-WINDOWS.md) — the same steps in its words.

You need about 15 minutes, once. No administrator password. 8 GB of memory is enough.

## 1. What you need

- Google Chrome, opened once.
- Claude Code or Codex, signed in with the plan you already pay for. You sign in yourself;
  never give your password to Visaly.

## 2. Put Visaly on this computer

Your helper runs the Mac installer (`install.sh`) for you. It puts Visaly in
your home folder, adds the browser part, and links Visaly into Claude Code or Codex.

Your Mac may offer to add its helper tools, or ask **allow this?** Click
**Install** or **Yes**. That is the only permission Visaly needs.

## 3. Open Visaly

Visaly opens in your browser and stays on this computer. Next time, open Visaly from your home folder.
The first time, Visaly asks one simple thing at a time: who you are, your CV and
documents, your goals, and your writing helper. Check what it shows you and change
anything wrong.

## 4. Add Visaly to Chrome

Visaly shows every click on one screen, in order, with still
pictures that never change by themselves — you switch pictures
by clicking their names. **Step 1: click “Get the folder ready.”**
Visaly makes a folder on your computer. Nothing downloads. Nothing
uploads. It shows **“✓ Folder ready: Visaly-extension”** in your home
folder and copies the path — you paste it later. **“Show me the
folder”** opens Finder with the folder highlighted, if you want to
see it first. If you have more than one Chrome profile, Visaly asks once
which one you use for job sites — before opening anything. Chrome then
opens only when you click the one button **“Open Manage extensions in my
Chrome”**, in that exact profile, so Chrome never asks you to pick and no
separate browser opens; checking again or coming back to the screen never
reopens it. Then, in order: on the **Manage extensions** page (or get
there yourself: **⋮ menu top right → Extensions → Manage extensions**, or
type **chrome://extensions** in the address bar) turn ON **Developer
mode** in the **top right corner** (just a switch Chrome asks for until
Visaly is in the Chrome Web Store, and you can turn it off again after),
click **Load unpacked** at the top left, then in the folder window —
**this is not an upload and there is no file to pick** — press **Cmd+Shift+G**, paste the folder path Visaly copied for you, press **Return** so the Visaly-extension folder is highlighted, then click **Select ONCE** (do not double-click it or look inside it).
Paste the pairing code Visaly shows, and click **Allow Visaly on employer
sites**. This lets Visaly fill forms in your own Chrome, where you are
already signed in. You can turn Allow off any time. If Chrome ever asks
which profile to use or asks you to sign in, close that window, do not
sign in, and come back to Visaly.

## 5. Final check

Visaly checks itself and says **Ready**. Only then apply for a job. Visaly never
presses Submit for you.

## If something stops

| What you see | What to do |
|---|---|
| Your Mac offers helper tools | Click Install, wait, then ask your helper to continue |
| Visaly says no writing helper is signed in | Sign in to Claude or Codex yourself, then come back |
| The page does not open | Visaly may already be open in another browser window |

Or copy these words to Claude Code or Codex:

> Visaly set-up stopped on my Mac. Please read AGENTS.md and
> docs/SETUP-FOR-AGENTS.md, work out what went wrong, fix it yourself if you
> safely can, and continue set-up. Only ask me to click Yes, sign in, or choose
> a simple option. Explain in plain words with no technical terms.

## Update or remove

Running the installer again updates Visaly and keeps your information.
Removing Visaly keeps your CVs and applications in your `job-apply-data` folder.
