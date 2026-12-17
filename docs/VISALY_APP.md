# Visaly app (local web app, installable as a PWA)

Installed by `install.sh` / `install.ps1` (see [INSTALL.md](INSTALL.md)). Start it with
`visaly`, which opens http://127.0.0.1:8765; in Chrome, the install icon in the address bar gives
it a window of its own. From a checkout: `PYTHONPATH=src .venv/bin/python -m ja.web.app`.

## How it is built

- **Core** (`src/ja/web/app.py`): FastAPI on 127.0.0.1 only. It refuses requests whose Host or
  Origin isn't this machine. It serves the API and the built web app (`src/ja/web/static`).
- **Worker** (`tasks.py`): a queue in the candidate database. Model steps (reading an ad,
  writing documents) run as short child processes, never two at once, with a memory guard
  (25% free memory needed to start; a step is stopped below 8%). Searches run in the worker
  thread. The same queue lets the core move to a server later while the worker stays on your computer.
- **Search** (`sources.py`): employer job boards (existing engine), Arbeitnow (EU, no key),
  Sweden's JobTech (official, no key), Adzuna (free key the user stores in their computer's password store), and any
  careers page through its published JobPosting data. LinkedIn and Indeed are not scraped.
- **Ad reader** (`extract.py`): the candidate's writer (Codex or Claude) reads each ad; a small
  local model (Qwen 4B on MLX or Ollama) is only a fallback when no writer answers. Anything not
  found in the ad's own words is dropped.
- **Forms** (`handoff.py`, `fill.js`, `agent.js`): a filled form opens in your own Chrome
  through the Visaly extension (`extension/`, same helper code) or in Visaly's own browser
  window; the helper fills it from the confirmed profile and saved answers and never presses
  Submit. Sign-in, MFA and CAPTCHAs are always the user's.
- **Assistant** (`assistant.py`): rules answer clear requests from the database; anything else
  goes to the local model in a child process.

## Frontend

React + Tailwind in `web/`. `npm run dev` (port 5173, proxies `/api`) or `npm run build`
(writes `src/ja/web/static`; CI fails if the committed bundle drifts from the sources).
The PWA shell (`web/public/sw.js`, copied into `static/`) caches only the app shell and
static assets, never `/api` data; bump its `SHELL` cache name when the shell changes.
The desktop window (`desktop/`, [DESKTOP-APP.md](DESKTOP-APP.md)) wraps the same server.
