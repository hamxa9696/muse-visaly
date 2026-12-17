# Visaly browser extension (Bit 29)

## How it works — and where it sits

Today Visaly opens forms in its own test browser (a plain Chromium with a
generated helper inside), because Google Chrome no longer loads a helper
from a folder. This extension is the same helper packaged properly, so it
can live in **your own Chrome** instead: your profile, your sign-ins, your
cookies. Forms then fill in the browser you already use, which is also the
browser sites are least likely to block (Bit 19, helper-first).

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
- **Popup** — pairing status, "Fill this tab", open the panel.
- **Panel** — the same side panel as in Visaly's browser: what was
  filled, what is left for you, waiting forms.
- **Options** — pairing (port + code) and site-access grants.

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

## Install (unpacked, for testing)

1. `python3 extension/build.py` (refreshes the generated copies).
2. In Chrome: `chrome://extensions` → Developer mode → **Load unpacked**
   → choose this `extension/` folder.
3. Run Visaly, then `ja forms extension-pairing` in a terminal; paste
   the port and code into the extension's Options and **Save and test**.
4. Open a form Visaly prepared and click **Fill this tab** — or grant
   site access in Options and let forms fill as they load.

## Chrome Web Store checklist (when publishing)

- [ ] Developer account, one-time fee, identity verification.
- [ ] `python3 extension/build.py --zip`; upload `visaly-extension.zip`.
- [ ] Privacy policy URL stating: data goes only to the local Visaly app;
      no collection, no sale, no remote code.
- [ ] Permission justifications (table above); single-purpose statement:
      fill application forms the local Visaly app prepared.
- [ ] Screenshots (popup, panel, options), 128px icon (generated mark —
      replace with the real logo file when supplied; never redrawn).
- [ ] Test instructions for reviewers: install Visaly locally, pair,
      open a sample form; note the localhost dependency up front.
- [ ] Expect review questions on optional broad host access — the
      activeTab path is the answer; keep the grant optional.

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
