"""Live setup proof (onboarding-confusion fix).

The first screen must never ask the person to guess whether a step is
done. Visaly checks itself: this module probes the computer, writer CLIs,
Chrome extension, form database and profile, then derives each setup
step as Done / Needs you / Waiting with plain proof lines. Probes are
safe: version commands only, short timeouts, no credentials read, no
model call (so no cost and no sign-in prompt from a mere page load).
"""
from __future__ import annotations

import json
import os
import platform
import re
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

from . import desktop, hosts, setupguide

_CACHE = {"at": 0.0, "value": None, "key": None, "started": 0.0,
          "generation": 0}
# A hello older than this is history, not proof the extension is
# still there on the current build; Chrome says hello on start and
# on every permission change, so a week is generous.
PAIRING_FRESH_SECONDS = 7 * 24 * 3600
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
        import tempfile
        done = runner([*command, "--version"], capture_output=True, text=True,
                      timeout=timeout, check=False,
                      env=hosts.plan_environment(),
                      cwd=tempfile.gettempdir(), **desktop.quiet_flags())
    except Exception:
        return False, ""
    line = _clean((done.stdout or done.stderr or "").splitlines()[0]
                  if (done.stdout or done.stderr) else "")
    return done.returncode == 0 and bool(line), line


def chrome_path(system=None):
    system = system or setupguide.system_name()
    places = []
    if system == "windows":
        # This computer's own folders first (per-user Chrome lives
        # under LOCALAPPDATA, and Program Files is not always on C:);
        # the fixed C: places are only a fallback.
        for base in ("LOCALAPPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)"):
            if os.environ.get(base):
                places.append(str(Path(os.environ[base]) / "Google"
                                  / "Chrome" / "Application" / "chrome.exe"))
    places += list(setupguide.CHROME_PLACES.get(
        system, setupguide.CHROME_PLACES["other"]))
    if system == "other":
        places += [str(Path.home() / ".local" / "bin" / "google-chrome"),
                   "/snap/bin/chromium",
                   str(Path.home() / ".local" / "share" / "flatpak"
                       / "exports" / "bin" / "com.google.Chrome")]
    for place in places:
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
            "linked": bool(path and answered and signed is not False),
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
    # One definition (Bit 58): paired = fresh hello from current
    # build. An old hello is history; extension storage may have
    # been cleared by reinstall, so code must be shown again.
    return {**status, "paired": pairing_proof(status, seen),
            "paired_fresh": pairing_proof(status, seen),
            "seen": seen}


def pairing_proof(status, seen, now=None):
    """Paired means a recent hello from the current build.

    An old hello, or one from a different build than this copy
    expects, is history — the extension may be gone or stale — so
    it must not turn the step Done."""
    seen = seen or {}
    at = seen.get("at")
    if not at:
        return False
    expected = (status or {}).get("expected_build")
    seen_build = seen.get("build") or (status or {}).get("seen_build")
    # A hello with no build is not proof of the current build, and a
    # different build is history: both fail, never pass by omission.
    if expected and str(seen_build or "") != str(expected):
        return False
    if (status or {}).get("build_mismatch") and expected \
            and str(seen_build or "") != str(expected):
        return False
    try:
        when = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
    except ValueError:
        return False
    now = now or datetime.now(UTC)
    age = (now - when).total_seconds()
    return -3600 <= age <= PAIRING_FRESH_SECONDS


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
    # Cache is per folder+profile: another candidate's proof must
    # never answer for this one.
    try:
        profile_key = json.dumps(profile or {}, sort_keys=True, default=str)
    except (TypeError, ValueError):
        profile_key = repr(profile)
    cache_key = (str(folder) if folder else "", profile_key,
                 id(runner) if runner else None)
    with _LOCK:
        if (not force and _CACHE["value"] is not None
                and _CACHE.get("key") == cache_key
                and now - _CACHE["at"] < CACHE_SECONDS):
            return _CACHE["value"]
        # Generation, not the clock, decides who may write the cache:
        # Windows' monotonic clock ticks coarsely, so an older collect
        # and a newer one can share a timestamp and the older, slower
        # one finishing last overwrote the newer proof.
        _CACHE["generation"] = _CACHE.get("generation", 0) + 1
        generation = _CACHE["generation"]
    system = setupguide.system_name()
    chrome = chrome_path(system)
    # NEVER run chrome.exe to probe it: on Windows `chrome --version`
    # opens a browser window instead of printing, and this check is
    # polled — that opened Chrome again and again. Found = answered.
    chrome_answered, chrome_version = (bool(chrome), "")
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
        # An older, slower collect finishing late must not overwrite
        # a newer collect's proof with its stale reading.
        if generation >= _CACHE.get("generation", 0):
            _CACHE.update(at=time.monotonic(), value=value,
                          key=cache_key, started=now,
                          generation=generation)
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
    found = [w for w in writers.values() if w["found"]]
    ext = checks["extension"]
    seen = ext.get("seen") or {}
    permission = seen.get("permission") or {}
    profile = checks.get("profile") or {}
    psteps = profile.get("steps") or {}
    started = bool(profile.get("started"))
    profile_done = bool(profile.get("done"))
    db = checks.get("form_database") or {}
    # Wrong-profile install is not installed for this person: when a
    # profile is chosen, only installed_in_chosen counts.
    chosen = ext.get("chosen_profile")
    installed_here = bool(ext.get("installed_in_chosen")) if chosen \
        else bool(ext.get("installed"))
    wrong_profile = bool(chosen and ext.get("installed")
                         and not ext.get("installed_in_chosen"))
    # Pairing proof must be recent and from the current build, even
    # when derive() is handed a raw status dict.
    checked_at = None
    try:
        checked_at = datetime.fromisoformat(
            str(checks.get("checked_at") or "").replace("Z", "+00:00"))
        if checked_at.tzinfo is None:
            checked_at = checked_at.replace(tzinfo=UTC)
    except ValueError:
        checked_at = None
    paired = pairing_proof(ext, seen) if seen.get("at") else bool(ext.get("paired_fresh", ext.get("paired")))
    perm_state = permission.get("state") or ext.get("permission_state")
    # Partial and declined are valid choices, not failures: the
    # person decided, and "Fill this tab" still works.
    perm_decided = perm_state in ("granted", "partial-https",
                                  "partial-tabs", "declined", "revoked")
    _ready = (ext.get("readiness") or {}).get("ready")
    extension_done = bool(_ready) if _ready is not None else \
        (installed_here and paired and perm_decided)
    if db.get("opted_out"):
        formdb_line = ("✓ Done. You chose not to use Visaly's form "
                       "lessons; that choice is saved.")
    elif db.get("installed_version") is not None:
        formdb_line = (f"✓ Done. Visaly's form lessons are on this "
                       f"computer (version {db['installed_version']}).")
    elif db.get("shipped_version") is not None:
        formdb_line = ("Visaly's form lessons come with Visaly and "
                       "are added when your profile starts.")
    else:
        formdb_line = "Visaly's form lessons could not be checked."

    computer_done = checks["python_ready"] and checks["chrome"]["found"]
    steps = [
        _step("computer", "done" if computer_done else "needs_you",
              "system" if computer_done else "you",
              ["✓ Done. Visaly checked this computer."
               if computer_done else "Visaly checked this computer.",
               ("Chrome is on this computer."
                if checks["chrome"]["found"]
                else "Chrome is not on this computer yet."),
               *([] if checks["python_ready"] else
                 ["This computer needs a newer Python. Ask your helper."])],
              None if computer_done else
              "Install Google Chrome, then click “I did it — check again”."),
        _step("install", "done", "system",
              ["✓ Done. Visaly is on this computer and running.",
               formdb_line]),
        _step("writer", "done" if checks["writer_linked"] else "needs_you",
              "system" if checks["writer_linked"] else "you",
              [*(f"✓ Done. {w['label']} is signed in and ready."
                 if w["linked"] else
                 f"{w['label']} is here, but you are not signed in yet."
                 if w["found"] and w["answered"]
                 and w.get("signed_in") is False else
                 f"{w['label']} is here. Visaly could not tell whether "
                 "you are signed in yet."
                 if w["found"] and w["answered"] else
                 f"{w['label']} did not answer. Try again."
                 if w["found"] else f"{w['label']} is not on this computer yet."
                 for w in writers.values()),
               ("The free writer on this computer is ready."
                if checks["local_writer"].get("state") == "ready"
                else "The free writer on this computer is not set up.")],
              None if checks["writer_linked"] else
              ("Sign in to Claude Code or Codex once, then click "
               "“I did it — check again”."
               if found else "Install Claude Code or Codex, sign in once, "
               "then click “I did it — check again”.")),
        _step("app", "done", "system",
              ["✓ Done. Visaly is open on this computer."]),
        _step("extension",
              "done" if extension_done else "needs_you", "you",
              [("✓ Done. Your folder is ready."
                if ext.get("folder_ready") or installed_here
                else "Your folder is not ready yet. Click “Get the folder "
                     "ready” in the guide below."),
               ("✓ Done. Visaly is in Chrome"
                + (f" in your “{chosen.get('name')}” profile."
                   if chosen and chosen.get("name") else ".")
                if installed_here else
                "Visaly is in a different Chrome profile, not the one "
                "you picked. Add it in the profile you picked."
                if wrong_profile else "Visaly is not in Chrome yet."),
               ("✓ Done. Visaly in Chrome said hello; your code worked."
                if paired else
                "Visaly in Chrome said hello before, but that proof is "
                "old or from an old copy. Open Chrome so it can say "
                "hello again."
                if seen.get("at") else
                "Visaly in Chrome has not said hello yet."),
               ("✓ Done. Visaly can work on employer sites (secure sites)."
                if perm_state == "granted" else
                "✓ Done. Visaly can work on employer sites (secure sites). "
                "Tab names are off, which is fine."
                if perm_state == "partial-https" else
                "✓ Done. You chose “Fill this tab” instead of Allow. "
                "That works, one form at a time."
                if perm_state in ("partial-tabs", "declined", "revoked") else
                "Allow is not on yet. The guide below shows the Allow click."
                if paired else "Allow comes last, in the guide below.")],
              None if extension_done
              else "Follow the guide below, one click at a time."),
        _step("about-you", "done" if profile_done else "needs_you", "you",
              [("✓ Done. Visaly knows about you." if profile_done else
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
                       ["✓ Done. Visaly is ready."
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
                    (f"Welcome — {len(needs)} thing needs you"
                     if len(needs) == 1 else
                     f"Welcome — {len(needs)} things need you"),
        "help_prompt": (needs[0] if needs else steps[-1])["prompt"],
    }


def overview(folder=None, profile=None, runner=None, force=False):
    return derive(collect(folder, profile, runner=runner, force=force))
