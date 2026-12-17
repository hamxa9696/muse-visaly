"""Live setup proof (onboarding-confusion fix).

The first screen must never ask the person to guess whether a step is
done. Visaly checks itself: this module probes the computer, writer CLIs,
Chrome extension, form database and profile, then derives each setup
step as Done / Needs you / Waiting with plain proof lines. Probes are
safe: version commands only, short timeouts, no credentials read, no
model call (so no cost and no sign-in prompt from a mere page load).
"""
from __future__ import annotations

import platform
import re
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

from . import setupguide

_CACHE = {"at": 0.0, "value": None}
_LOCK = threading.Lock()
CACHE_SECONDS = 20


def _clean(text, limit=90):
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    # Version output should be boring; never echo credential-shaped text.
    text = re.sub(r"(?i)\b(bearer|token|password|secret|api[_-]?key)\b\S*", "[hidden]", text)
    return text[:limit]


def probe_version(command, runner=None, timeout=2.5):
    """Run `<cli> --version` only. Returns (answered, first line)."""
    if not command:
        return False, ""
    runner = runner or subprocess.run
    try:
        done = runner([*command, "--version"], capture_output=True, text=True,
                      timeout=timeout, check=False)
    except Exception:
        return False, ""
    line = _clean((done.stdout or done.stderr or "").splitlines()[0]
                  if (done.stdout or done.stderr) else "")
    return done.returncode == 0 and bool(line), line


def chrome_path(system=None):
    system = system or setupguide.system_name()
    for place in setupguide.CHROME_PLACES.get(system, setupguide.CHROME_PLACES["other"]):
        if Path(place).is_file():
            return place
    import shutil
    return shutil.which("google-chrome") or shutil.which("chrome") or shutil.which("chromium")


def _writer_probes(runner=None):
    from . import hosts
    out = {}
    for name, label in (("claude", "Claude Code"), ("codex", "Codex")):
        path = hosts.binary(name)
        answered, version = (False, "")
        if path:
            answered, version = probe_version(hosts.launcher(path), runner=runner)
        signed = hosts.signed_in(name) if path else False
        out[name] = {
            "label": label, "found": bool(path), "answered": answered,
            "version": version, "signed_in": signed,
            "linked": bool(path and answered and signed is True),
        }
    return out


def _local_writer():
    try:
        from .web import localmodel
        return localmodel.status()
    except Exception:
        return {"state": "needs_app"}


def _extension(folder):
    try:
        from . import extension_place
        status = extension_place.status(folder)
    except Exception:
        status = {"installed": False, "profiles": [], "chrome_found": bool(chrome_path()),
                  "store_url": None}
    seen = {}
    if folder:
        try:
            from .web import handoff
            seen = handoff.extension_seen(folder) or {}
        except Exception:
            seen = {}
    return {**status, "paired": bool(seen.get("at")), "seen": seen}


def _form_database(folder):
    try:
        from . import formdb
        if folder:
            return formdb.status(folder)
        pack = formdb.load_bundled()
        return {"shipped_version": pack["database_version"],
                "shipped_entries": len(pack["entries"]),
                "installed_version": None, "opted_out": False}
    except Exception:
        return {"shipped_version": None, "shipped_entries": 0,
                "installed_version": None, "opted_out": False}


def collect(folder=None, profile=None, runner=None, force=False):
    """All proof, in one place. Cached briefly; Recheck passes force."""
    now = time.monotonic()
    with _LOCK:
        if not force and _CACHE["value"] is not None and now - _CACHE["at"] < CACHE_SECONDS:
            return _CACHE["value"]
    system = setupguide.system_name()
    chrome = chrome_path(system)
    chrome_answered, chrome_version = probe_version([chrome], runner=runner) if chrome else (False, "")
    writers = _writer_probes(runner=runner)
    local = _local_writer()
    value = {
        "checked_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "system": system,
        "os": _clean(f"{platform.system()} {platform.release()}"),
        "python": ".".join(str(n) for n in sys.version_info[:3]),
        "python_ready": sys.version_info >= (3, 11),
        "chrome": {"found": bool(chrome), "answered": chrome_answered,
                   "version": chrome_version},
        "writers": writers,
        "local_writer": local,
        "writer_linked": any(w["linked"] for w in writers.values())
                         or local.get("state") == "ready",
        "app_answering": True,  # this response itself is the proof
        "extension": _extension(folder),
        "form_database": _form_database(folder),
        "profile": profile or {},
    }
    with _LOCK:
        _CACHE.update(at=time.monotonic(), value=value)
    return value


def _step(key, state, who, proof, action=None):
    base = next(s for s in setupguide.STEPS if s["key"] == key)
    return {**base, "state": state, "done": state == "done", "who": who,
            "proof": [p for p in proof if p], "action": action,
            "status_label": {"done": "Done", "needs_you": "Needs you",
                             "waiting": "Waiting", "checking": "Checking"}[state]}


def derive(checks):
    """Truthful step states from proof — never from a manual tick."""
    writers = checks["writers"]
    linked = [w for w in writers.values() if w["linked"]]
    found = [w for w in writers.values() if w["found"]]
    ext = checks["extension"]
    seen = ext.get("seen") or {}
    permission = seen.get("permission") or {}
    profile = checks.get("profile") or {}
    psteps = profile.get("steps") or {}
    started = bool(profile.get("started"))
    profile_done = bool(profile.get("done"))
    db = checks["form_database"]

    computer_done = checks["python_ready"] and checks["chrome"]["found"]
    steps = [
        _step("computer", "done" if computer_done else "needs_you",
              "system" if computer_done else "you",
              [f"System check ran just now on {checks['os']}.",
               f"Python {checks['python']} is ready." if checks["python_ready"]
               else f"Python {checks['python']} is too old; Visaly needs 3.11 or newer.",
               (f"Chrome answered: {checks['chrome']['version']}."
                if checks["chrome"]["answered"] else
                "Chrome was found on this computer." if checks["chrome"]["found"]
                else "Chrome was not found yet.")],
              None if computer_done else "Install Google Chrome, then press Check again."),
        _step("install", "done", "system",
              ["Visaly is installed and running — this page is served by it.",
               (f"Form database v{db['installed_version']} imported "
                f"({db['shipped_entries']} structure lessons)."
                if db.get("installed_version") else
                f"Form database v{db.get('shipped_version')} ships with Visaly "
                f"({db.get('shipped_entries', 0)} structure lessons); it imports "
                "when your profile is created.")]),
        _step("writer", "done" if checks["writer_linked"] else "needs_you",
              "system" if checks["writer_linked"] else "you",
              [*(f"{w['label']} answered ({w['version']}) and sign-in was found — linked."
                 if w["linked"] else
                 f"{w['label']} answered ({w['version']}), but sign-in is not proven yet."
                 if w["found"] and w["answered"] else
                 f"{w['label']} was found but did not answer the quick test."
                 if w["found"] else f"{w['label']} was not found on this computer."
                 for w in writers.values()),
               ("Free local writer is ready." if checks["local_writer"].get("state") == "ready"
                else "Free local writer is not set up.")],
              None if checks["writer_linked"] else
              ("Sign in to Claude Code or Codex once, then press Check again."
               if found else "Install Claude Code or Codex, sign in once, then press Check again.")),
        _step("app", "done", "system",
              ["Visaly answered this check just now on this computer."]),
        _step("extension",
              "done" if ext.get("installed") and ext.get("paired")
              and permission.get("state") == "granted"
              else "needs_you", "you",
              [("✓ Folder ready: Visaly-extension "
                + (ext.get("folder_where") or "on your computer") + "."
                if ext.get("folder_ready") or ext.get("installed")
                else "Folder not made yet — Step 1 in the guide makes it. "
                     "Nothing downloads. Nothing uploads."),
               ("Visaly is installed in Chrome"
                + (f", in your “{ext['chosen_profile']['name']}” profile"
                   if ext.get("chosen_profile") and ext.get("installed_in_chosen")
                   else "") + "."
                if ext.get("installed") else "Visaly is not in Chrome yet."),
               (f"Extension paired and last said hello {seen.get('at')}."
                if ext.get("paired") else "Extension has not paired with Visaly yet."),
               ("Employer-site access: granted." if permission.get("state") == "granted"
                else "Employer-site access: not proven yet — the guide below shows the Allow click."
                if ext.get("paired") else "Employer-site access comes after pairing, in the guide below.")],
              None if ext.get("installed") and ext.get("paired")
              and permission.get("state") == "granted"
              else "Follow the guide below: Step 1 gets the Visaly folder ready on your computer, then one click at a time in your own Chrome, with a picture of where to click."),
        _step("about-you", "done" if profile_done else "needs_you", "you",
              [("Your profile is complete and confirmed." if profile_done else
                "Your name and email are saved; finish the sections below."
                if started else "Start with your name and email below."),
               *[f"{label}: {'done' if psteps.get(key) else 'not yet'}."
                 for key, label in (("documents", "Documents"), ("answers", "Goals"),
                                    ("profile", "Profile"), ("knowledge", "What Visaly knows"),
                                    ("sending", "Sending choice")) if started]],
              None if profile_done else "Complete the highlighted section below."),
    ]
    ready = all(s["state"] == "done" for s in steps)
    steps.append(_step("check", "done" if ready else "waiting", "system",
                       ["Every check above passed. Visaly is ready."
                        if ready else
                        "This turns green by itself when every step above is Done."]))
    for i, step in enumerate(steps):
        step["number"] = i + 1
    needs = [s for s in steps if s["state"] == "needs_you"]
    return {
        "checked_at": checks["checked_at"], "system": checks["system"],
        "checks": checks, "steps": steps,
        "done_count": sum(s["state"] == "done" for s in steps),
        "needs_you_count": len(needs),
        "waiting_count": sum(s["state"] == "waiting" for s in steps),
        "total": len(steps), "ready": ready,
        "next": needs[0] if needs else None,
        "headline": "Visaly is ready." if ready else
                    f"Welcome — {len(needs)} thing{'s' if len(needs) != 1 else ''} need you",
        "help_prompt": (needs[0] if needs else steps[-1])["prompt"],
    }


def overview(folder=None, profile=None, runner=None, force=False):
    return derive(collect(folder, profile, runner=runner, force=force))
