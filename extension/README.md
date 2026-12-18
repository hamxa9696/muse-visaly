# Visaly browser extension

The current build stamp lives in `build.json` (and must match the
app, the scripts, the pages and `manifest.json` — a test checks all
of them agree). This file describes the extension as it works today;
the Bit numbers in it are the history of how each piece arrived.

## How it works — and where it sits

Forms fill in **your own Chrome** through this extension: your profile,
your sign-ins, your cookies — also the browser sites are least likely to
block (Bit 19, helper-first). It is the same helper Visaly's own browser
window carries, packaged properly for Chrome; that window remains the
fallback when the extension is not installed or not allowed on a site.

The pieces:

- **Service worker** (`service-worker.js`) — a relay and injector only. It
  talks to Visaly on this computer (`127.0.0.1`, paired port + code),
  relays only allowlisted filler paths, and puts the bundled
  `fill.js`/`agent.js` into tabs. It loads no remote code.
- **fill.js / agent.js** — the exact helper code from `src/ja/web/`,
  copied by `build.py` with a hash stamp (`build.json`); tests fail if
  the copies drift. The agent asks Visaly whether the page is a form it
  opened, fills it, watches for your Submit confirmation, and never
  presses Submit itself.
- **Popup** — truthful pairing/server status, employer-site access
  state, one-click recommended grant, "Fill this tab", open the panel.
- **Panel** — the same side panel as in Visaly's browser: what was
  filled, what is left for you, waiting forms.
- **Options** — first-run onboarding: check-first pairing ("Check and
  save code": the worker probes the entered port, then 8765/8766, for
  Visaly's front page without the code, sends the code only to Visaly,
  and saves only after a 200 — a wrong code never overwrites a working
  one), the recommended employer-site grant with a Continue/success
  summary per permission state, revoke instructions, local log.
- **core.js** — shared pure logic (permission state machine, bounded
  retry timing, plain failure words, local-log rules) used by the
  worker, popup and options so they never disagree; tested in Node
  (`tests/extension_harness.js`).

Nothing leaves the computer: the only network the extension can reach is
`127.0.0.1`. Answers travel from the local Visaly app into the page;
reports travel back the same way.

## Permissions, and why each is there

| Permission | Why |
|---|---|
| `activeTab` | Fill the one tab you clicked "Fill this tab" on — no standing access. |
| `scripting` | Put fill.js/agent.js into that tab (or granted sites). |
| `storage` | Pairing (port/code) and which tab holds which application. |
| `sidePanel` | The Visaly panel beside the form. |
| host `http://127.0.0.1/*` | Talk to Visaly on this computer. The only standing host access. |
| optional hosts `https://*/*`, `http://*/*` | Only if you grant it in Options: auto-fill employer forms as they load. Without it, filling is one explicit click per tab. Revocable any time. |
| optional `tabs` | Only if you grant it: the panel can see which tab holds which form. |

There is deliberately no broad standing host permission, no `cookies`,
no `webRequest`, no history, no downloads permission.

## Employer-site permission: the granted flow (Bit 30)

**Recommended default: grant employer-site access (`https://*/*`) plus
`tabs`.** That is what makes forms fill as they load in the candidate's
own Chrome. First install opens the Options onboarding (Step 1 pair,
Step 2 grant); the popup also offers the same one-click grant whenever
access is not fully in place.

Chrome requires the candidate to grant optional access themselves —
**no extension can grant itself site access silently, and Visaly does
not try.** The button only triggers Chrome's own confirmation prompt.
The manifest keeps standing host access at `http://127.0.0.1/*` only;
employer sites and `tabs` stay in `optional_host_permissions` /
`optional_permissions` (audit-tested, `tests/test_extension.py`).

Every state is detected and said plainly in popup + options
(`core.js: permissionState`, history remembered in `storage.local`):

| State | Meaning | Behaviour |
|---|---|---|
| `not-asked` | first run | onboarding + recommended grant offered |
| `granted` | https + tabs | forms fill as they load; panel sees tab titles |
| `partial-https` | https, no tabs | auto-fill works; panel best on front tab |
| `partial-tabs` | tabs, no https | panel sees titles; fill is per-click |
| `declined` | asked, said no | "Fill this tab" (activeTab) per form; re-ask any time |
| `revoked` | granted before, since removed | auto-fill stops at once; per-click fallback |

Granting https immediately injects into employer forms already open
(any window). Revoking (Chrome menu → Extensions → Visaly form filler
→ Site access → "On click", or remove the extension) is noticed via
`permissions.onRemoved`, logged locally, and reflected in popup/options
without a restart. Declining breaks nothing: activeTab "Fill this tab"
always works, one explicit click at a time.

## Robustness (Bit 30)

- **Service-worker restart / browser restart / extension update:**
  pairing + onboarding history live in `storage.local`; claims and the
  duplicate-injection guard in `storage.session`. On startup/update the
  worker re-tests pairing (`/hello`) and re-injects into already-open
  granted https tabs; first install opens onboarding, updates do not.
  A missing pairing shows "not paired" — re-pair, never guess.
- **Tab navigation / SPA / frame replacement:** injection retries are
  bounded (400 ms, 1.2 s, 3 s) for frame-gone style failures, then stop
  with plain words. SPA route changes re-inject to wake the agent
  (Bit 22); the duplicate guard (in-flight map + session record,
  serialised updates) stops navigation+SPA double-injection, while an
  explicit "Fill this tab" always wakes the agent.
- **CSP / restricted pages:** browser pages, the Web Store and
  policy-blocked pages produce a plain message in the popup and a
  local log entry — never a silent failure, never a retry loop.
- **Localhost server down/restart:** status distinguishes unpaired /
  answering / down / wrong-code (401, e.g. after rotation). A down
  server schedules bounded reconnect (5 s → 60 s cap) while the worker
  lives; popup open, tab load, browser start and update all re-check
  at once. No `alarms` permission is taken just to poll a local app.
- **Token rotation / re-pair:** `ja forms extension-pairing --rotate`
  replaces the pairing code server-side (old code dies at once, for
  the extension and Visaly's own browser alike); paste the new code in
  Options. A storage change re-tests pairing immediately.
- **Multiple windows:** claims are per-tab across all windows; the
  side panel opens in the form's window; grant/update injection covers
  every window's open forms.
- **Local-only error log:** last 100 state changes in `storage.local`,
  viewable in Options. Fixed fields only, addresses reduced to
  origin+path (query strings dropped), credential-shaped text and
  application ids redacted, no answers ever recorded, nothing sent
  anywhere — there is no telemetry.

## Wrapper recommendation (assessed Bit 30; desktop window and PWA since built)

Should Visaly's web app get a lightweight local wrapper instead of
"localhost web app + extension"? Trade-offs on an 8 GB Mac/Windows PC:

| Option | Size / RAM | Install & update | Security / risk |
|---|---|---|---|
| **Current: localhost app + own Chrome + extension** | No extra runtime; reuses candidate's Chrome | Python/Chromium install friction; updates via verified release manifest (Bit 28) | Smallest new surface; extension grant is candidate-controlled; filling in own profile is least likely blocked |
| PWA (installable localhost page) — **built** | ~0; browser window chrome only | Already shipped (`web/public/sw.js`); still needs local server running | Same localhost boundary; shell cached, `/api` data never cached |
| Desktop window (`desktop/`) — **built** | Small native wrapper (Mac Swift/WKWebView, Windows counterpart); no second Chromium | Installed by the same installer; see `docs/DESKTOP-APP.md` | Localhost-only navigation; forms still open in the person's own browser |
| Tauri shell + Python sidecar | ~5-15 MB shell + sidecar; OS webview RAM | Native window, signed auto-update possible; but Rust toolchain, macOS notarisation + Windows signing, sidecar packaging (PyInstaller-class) for both OSes | New native surface + signing keys to protect; webview differences (WKWebView/WebView2) to test |
| Electron | ~150-300 MB, second Chromium, heavy RAM on 8 GB | Mature auto-update/signing story | Largest surface; duplicates the browser the candidate already has |

**Recommendation stands: localhost web app + extension**, with the
desktop window and PWA as window dressing around the same server. A
heavier wrapper would not remove the Python backend, the pairing, or
the extension grant — it would only re-skin the dashboard window at
real packaging/signing cost. Revisit only if live proof shows
install/update friction is the measured blocker; never Electron on
8 GB machines.

## Install from the Visaly portal (the normal way)

Visaly's own pages carry an **“Add Visaly to your Chrome”** guide (set-up
page and Settings): one screen: short lines in order, still pictures switched
only by clicking their names, never by a timer. The one truthful sequence everywhere (portal,
Settings, script output, docs) is: choose your Chrome profile (only when
you have several — asked once, before anything opens, then remembered) →
Developer mode on → Load unpacked → choose the Visaly-extension folder →
pair → Allow on employer sites → done. Visaly rebuilds/stages the
extension, copies the folder path to the clipboard, and opens the person's
own already-used profile at `chrome://extensions` via a validated
`--profile-directory`, so Chrome never shows its "which profile?" picker
and no test browser opens in the normal flow. Chrome opens ONLY from the
one explicit button "Open Manage extensions in my Chrome", exactly once
per click: preparing, polling, auto-advance, check-again and re-entering
the screen never launch it, and the launch record is kept on disk (the
guide's "Copy help report" button shares profile names/directories and
launch times/arguments only — no emails, cookies or history). The
Developer-mode step teaches the route with animated frames (⋮ menu →
Extensions → Manage extensions, then the switch in the top right
corner), and the folder step says "Pick the folder named
Visaly-extension. Click Select / Select Folder one time." with a
small paste help line only; the path is re-copied from the
"Copy for Ctrl+V" / "Copy for Cmd+V" button. The code step says
the code is in the Visaly app, in the highlighted box labelled
"Your code — from the Visaly app", and the extension page
Chrome opened has an empty box;
never say "pairing" to the person. The staged folder
is revealed in Finder/Explorer only from the explicit "Show me the
folder" button, never by itself. Profile names come from
Chrome's Local State so the person can recognise theirs; email addresses
are never read out or stored, and cookies/history/passwords are never
touched. Steps auto-advance on real proof (Developer-mode switch,
extension present in the chosen profile, paired hello, Allow granted);
"Load unpacked" has no readable proof, so it is confirmed by the person
and labelled as such. The prepare endpoint's only input is an optional
profile directory, validated against the enumerated profiles before it
can reach a command, behind the dashboard's `x-visaly-app` CSRF header;
the separate open endpoint additionally requires the explicit flag only
that one button sends.

When the extension is published, set `VISALY_EXTENSION_STORE_URL`
(or `extension.store_url` in `policy.json`) to the Chrome Web Store
listing (`https://chromewebstore.google.com/detail/<name>/<32-letter
id>`; validated, anything else ignored). The same portal button then
opens the listing, where **Add to Chrome → Add extension** is the only
click, followed by pair + Allow in the onboarding page.

## Install (unpacked, for testing) — placement helper

Double-click **`Place Extension.command`** (Mac) or
**`Place Extension.cmd`** (Windows) in the project folder, or run:

    python3 scripts/place_extension.py        # Windows: py scripts\place_extension.py

It rebuilds the extension, stages it in a stable `~/Visaly-extension`
folder, copies that folder's path to the clipboard, opens the person's
own Chrome profile at `chrome://extensions`, and prints the clicks only
the person can make, one at a time: Developer mode on → **Load
unpacked** → choose the folder (path already copied; Mac Cmd+Shift+G
then paste, Windows paste into the folder box) → pair in Options
(`ja forms extension-pairing` shows port + code) → **Allow Visaly on
employer sites**. With several Chrome profiles it refuses to guess:
`--list-profiles` shows them (names only) and `--profile "Profile 1"`
opens exactly that one; a single profile is used silently. Verify
afterwards with
`python3 scripts/place_extension.py --check` (reads Chrome's own
profile record and whether Visaly answers). For a quick look without
touching your own Chrome: `--test-profile` launches a throwaway Chrome
profile with `--load-extension` — a test browser, no sign-ins kept.

**Honest Chrome limit:** normal Chrome will not let any script silently
install an unpacked extension into a person's profile — a deliberate
safety rule, and Visaly does not bypass it. Silent installation exists
only via the Chrome Web Store (published extension, one Add-to-Chrome
click) or an organisation policy (`ExtensionInstallForcelist`) on a
managed, admin-owned device. The policy route is documented here for
completeness only: it is for an organisation's own managed computers,
is never the default, and is not a way around a person's choice.

## Chrome Web Store checklist (when publishing)

A Chrome Web Store listing — **unlisted** is enough — is the only true
one-click route: Add to Chrome → Add extension, with no Developer mode,
no Load unpacked and no folder to choose. Until it exists, the guided
unpacked sequence above is the honest route; nothing in Visaly can
silently install an unpacked extension, and it must never pretend
otherwise. This checklist is preparation only: do not publish or create
accounts without the owner's explicit go-ahead.

- [x] Submission pack prepared: `python3
      scripts/package_store_extension.py` builds and verifies
      `extension/visaly-extension.zip` (reproducible bytes; the zip
      carries the extension only — no `README.md`, no `build.json`);
      paste-ready listing copy,
      privacy-policy draft, reviewer notes and screenshot checklist in
      `extension/store/`; owner steps in `docs/CHROME-WEB-STORE-PACK.md`.
- [ ] Owner decision: publish unlisted; developer account, one-time fee,
      identity verification (owner's own account and payment).
- [ ] Upload `visaly-extension.zip` as an unlisted item; keep the
      listing URL for
      `VISALY_EXTENSION_STORE_URL` / policy.json `extension.store_url`
      (the portal then opens the listing in the chosen profile and the
      guide collapses to Add → pair → Allow).
- [ ] Privacy policy URL stating: data goes only to the local Visaly app;
      no collection, no sale, no remote code.
- [ ] Permission justifications (table above); single-purpose statement:
      fill application forms the local Visaly app prepared.
- [ ] Screenshots (popup, panel, options). Icons are the app's real
      logo (`web/public/icon-512.png`) resized by `build.py` in pure
      Python — never redrawn.
- [ ] Test instructions for reviewers: install Visaly locally, pair,
      open a sample form; note the localhost dependency up front.
- [ ] Expect review questions on optional broad host access — the
      activeTab path is the answer; keep the grant optional.
- [ ] After approval: verify Add to Chrome in a multi-profile Chrome
      lands in the chosen profile, then retire the Developer-mode steps
      from the guide for store installs.

## Firefox and Safari notes

- **Firefox**: MV3 with `background.scripts` instead of a service worker
  (or the event-page shim), `browser.*` promise APIs, side panel becomes
  `sidebar_action`; optional host permissions behave similarly. The
  relay/allowlist design carries over unchanged.
- **Safari**: needs the Xcode converter (`safari-web-extension-converter`)
  and an app wrapper; side panel is not available, so the popup carries
  status and the panel opens as a tab. Pairing and localhost relay are
  the same. Both ports are packaging work, not redesign — the helper
  code is shared.

## Old copy still running? Repair (Bit 50)

Chrome loads an unpacked extension from the exact folder it was pointed
at. If that folder is an old copy (home folder, Desktop, data folder)
while staging updated Downloads, the reload arrow keeps the old —
possibly broken — script: dead buttons, endless "Checking…".

Staging now updates **every** known Visaly-extension folder (Downloads,
Desktop, home, Visaly's data folder, and the exact folder Chrome
records loading from), each file replaced whole and hash-verified;
nothing else in those folders is deleted. The app detects a stale build
in any of them (or an old hello) and shows **Repair Visaly in Chrome**:
one click restages everything and opens Manage extensions; the person
then clicks Remove → Load unpacked → Downloads/Visaly-extension.
Success is proven by the extension page header reading
"Build bit59-1 · buttons ready ✓" (a dead script leaves "starting…")
and by the new build's hello — never assumed.
