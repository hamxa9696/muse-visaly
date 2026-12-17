"""Portal-triggered extension placement (dashboard button).

The candidate follows one guided sequence in Visaly — the same words
everywhere: choose your Chrome profile (only when you have several,
asked once before anything opens) -> Developer mode on -> Load
unpacked -> choose the Visaly-extension folder -> pair -> Allow on
employer sites -> done. Visaly stages/builds the extension, copies its
folder path to the clipboard, and opens the person's own, already-used
Chrome profile at chrome://extensions via a validated
--profile-directory, so Chrome never shows its "which profile?"
picker and never opens a test browser. Normal Chrome cannot silently
install an unpacked extension and Visaly does not bypass that; the
Chrome Web Store listing (VISALY_EXTENSION_STORE_URL, or policy.json
extension.store_url) is the only true one-click route, and the same
profile targeting applies there.

Profile names are read from Chrome's Local State so the person can
recognise their profile; email addresses are never read out or stored,
and cookies/history/passwords are never touched. The only profile
value ever passed to Chrome is one validated against that enumerated
list. One click opens Chrome once: a short guard makes repeat calls
(polling, re-renders, double clicks) report "already open" instead of
reopening Chrome or its picker.
"""
import importlib.util
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[2]
STORE_HOSTS = {"chromewebstore.google.com"}
_STORE_PATH = re.compile(r"^/detail/[a-z0-9-]+/[a-z]{32}/?$")
_OPEN_LOCK = threading.Lock()
_LAST_OPEN = {"at": 0.0, "profile": None, "url": None}
OPEN_GUARD_SECONDS = 15


def _helper():
    spec = importlib.util.spec_from_file_location(
        "visaly_place_extension", ROOT / "scripts" / "place_extension.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def store_url(folder=None, environ=None):
    """Configured Web Store listing, validated; anything else is ignored."""
    environ = os.environ if environ is None else environ
    url = environ.get("VISALY_EXTENSION_STORE_URL") or ""
    if not url and folder is not None:
        try:
            data = json.loads((Path(folder) / "policy.json").read_text("utf-8"))
            url = str((data.get("extension") or {}).get("store_url") or "")
        except Exception:
            url = ""
    if not url:
        return None
    parsed = urlparse(url)
    if (parsed.scheme != "https" or parsed.hostname not in STORE_HOSTS
            or parsed.username or parsed.password or parsed.query
            or not _STORE_PATH.match(parsed.path)):
        return None
    return url


def _choice_path(folder=None):
    if folder is not None:
        return Path(folder) / "chrome-profile-choice.json"
    from .db import data_root
    return data_root() / "chrome-profile-choice.json"


def remembered_profile(folder, profiles):
    """The profile chosen once before, if it still exists."""
    try:
        data = json.loads(_choice_path(folder).read_text("utf-8"))
        directory = data.get("directory")
    except Exception:
        return None
    helper = _helper()
    return helper.validate_profile(directory, profiles)


def remember_profile(folder, profile):
    """Store only the profile directory + display name. Never an email."""
    try:
        path = _choice_path(folder)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(
            {"directory": profile["directory"], "name": profile["name"]},
            indent=1) + "\n", "utf-8")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    except Exception:
        pass  # remembering is a kindness, never a blocker


def choose_profile(folder, profiles, requested=None):
    """Resolve which profile to open, or None when the person must pick.

    An explicit request is validated against the enumerated list; a
    remembered choice is reused; a single profile is used silently.
    Several profiles with no choice yet returns None so the portal can
    ask once, before opening anything.
    """
    helper = _helper()
    if requested is not None:
        return helper.validate_profile(requested, profiles)
    remembered = remembered_profile(folder, profiles)
    if remembered:
        return remembered
    if len(profiles) == 1:
        return profiles[0]
    return None


def _seen(folder):
    try:
        from .web import handoff
        return handoff.extension_seen(folder) or {}
    except Exception:
        return {}


def status(folder=None):
    helper = _helper()
    staged = Path.home() / "Visaly-extension"
    profiles = helper.chrome_profiles()
    chosen = choose_profile(folder, profiles)
    hits = helper.installed_in_chrome(staged)
    chosen_hits = [h for h in hits if chosen
                   and h["profile"] == chosen["directory"]]
    seen = _seen(folder)
    permission = seen.get("permission") or {}
    value = {
        "installed": bool(hits),
        "installed_in_chosen": bool(chosen_hits),
        "profiles": [hit["profile"] for hit in hits],
        "chrome_profiles": profiles,
        "chosen_profile": chosen,
        "needs_profile_choice": chosen is None and len(profiles) > 1,
        "developer_mode": (helper.developer_mode(chosen["directory"])
                           if chosen else None),
        "paired": bool(seen.get("at")),
        "permission_state": permission.get("state") or None,
        "system": helper.system_name(),
        "store_url": store_url(folder),
        "staged_folder": str(staged),
        "chrome_found": bool(helper.find_chrome()),
        "honest_limit": "Chrome cannot silently install an unpacked "
                        "extension; the guided clicks finish it. The "
                        "Chrome Web Store is the only one-click route.",
    }
    value["guide"] = guide_state(value)
    return value


GUIDE_STEPS = ("profile", "developer", "load", "folder", "pair",
               "allow", "done")


def guide_state(value, manual=()):
    """One-click-at-a-time state from proof, never from guessing.

    Developer mode, installed, paired and Allow advance on real proof
    (Chrome's own records and the extension's hello). "Load unpacked"
    has no readable proof of its own — Chrome exposes nothing between
    that click and the folder being chosen — so it may be confirmed
    manually, labelled as such in the UI; choosing the folder is then
    proven by the extension appearing in the chosen profile.
    """
    manual = set(manual or ())
    installed = bool(value.get("installed_in_chosen")
                     or (value.get("installed")
                         and not value.get("chosen_profile")))
    store = bool(value.get("store_url"))
    done = {
        "profile": bool(value.get("chosen_profile"))
                   or not value.get("needs_profile_choice"),
        "developer": store or installed
                     or value.get("developer_mode") is True
                     or "developer" in manual,
        "load": store or installed or "load" in manual,
        "folder": store or installed,
        "pair": bool(value.get("paired")),
        "allow": value.get("permission_state") == "granted",
    }
    done["done"] = installed and done["pair"] and done["allow"]
    steps = []
    current = None
    for key in GUIDE_STEPS:
        if done[key]:
            state = "done"
        elif current is None:
            state = "current"
            current = key
        else:
            state = "todo"
        steps.append({"key": key, "state": state})
    return {"steps": steps, "current": current,
            "complete": done["done"]}


def _open_once(helper, chrome, chosen, url, opener=None, force=False):
    """Open Chrome once. Repeat calls inside the guard window for the
    same profile+page report already-open instead of reopening Chrome
    (and its profile picker) on every poll, re-render or double click."""
    now = time.monotonic()
    with _OPEN_LOCK:
        if (not force and chrome
                and _LAST_OPEN["profile"] == (chosen or {}).get("directory")
                and _LAST_OPEN["url"] == url
                and now - _LAST_OPEN["at"] < OPEN_GUARD_SECONDS):
            return False, True
        if chrome:
            helper.open_extensions_page(
                chrome, (chosen or {}).get("directory"),
                runner=opener, url=url)
            _LAST_OPEN.update(at=now,
                              profile=(chosen or {}).get("directory"),
                              url=url)
            return True, False
    return False, False


def place(folder, opener=None, profile_directory=None, force_open=False):
    """Stage/build, clipboard the folder path, open the chosen profile.

    With several profiles and no choice yet, nothing opens: the result
    asks the portal to show the profile cards first.
    """
    helper = _helper()
    profiles = helper.chrome_profiles()
    if profile_directory is not None:
        chosen = helper.validate_profile(profile_directory, profiles)
        if chosen is None:
            return {"mode": "choose-profile", "opened": False,
                    "needs_profile_choice": True,
                    "chrome_profiles": profiles,
                    "error": "That profile was not recognised. "
                             "Choose one of these."}
        remember_profile(folder, chosen)
    else:
        chosen = choose_profile(folder, profiles)
    if chosen is None and len(profiles) > 1:
        return {"mode": "choose-profile", "opened": False,
                "needs_profile_choice": True,
                "chrome_profiles": profiles}
    url = store_url(folder)
    chrome = helper.find_chrome()
    if url:
        opened, already = _open_once(helper, chrome, chosen, url,
                                     opener=opener, force=force_open)
        return {"mode": "store", "store_url": url, "opened": opened,
                "already_open": already, "chosen_profile": chosen,
                "steps": ["Click “Add to Chrome”.",
                          "Click “Add extension” when Chrome asks.",
                          "Visaly opens its set-up page: paste the "
                          "pairing code, then click “Allow Visaly on "
                          "employer sites” and Allow."]}
    staged = helper.stage()
    copied = helper.copy_to_clipboard(str(staged))
    opened, already = _open_once(helper, chrome, chosen,
                                 "chrome://extensions", opener=opener,
                                 force=force_open)
    pairing = None
    try:
        from .web import handoff  # pairing code, profile or no profile

        pairing = {"port": handoff.PORT, "code": handoff.token(folder)}
    except Exception:
        pairing = None
    system = helper.system_name()
    if system == "mac":
        folder_step = ("Press Cmd+Shift+G, paste the copied path, "
                       "press Return, then click Select."
                       if copied else
                       f"Press Cmd+Shift+G, type {staged}, press "
                       "Return, then click Select.")
    elif system == "windows":
        folder_step = ("Paste the copied path into the folder box at "
                       "the bottom, then click Select Folder."
                       if copied else
                       f"Type {staged} into the folder box at the "
                       "bottom, then click Select Folder.")
    else:
        folder_step = ("Choose the Visaly-extension folder"
                       + (" — its path is already copied, just paste it."
                          if copied else f" — it is at {staged}."))
    return {
        "mode": "unpacked", "opened": opened, "already_open": already,
        "chrome_found": bool(chrome), "chosen_profile": chosen,
        "chrome_profiles": profiles, "system": system,
        "staged_folder": str(staged), "path_copied": copied,
        "pairing": pairing,
        "steps": [
            "Turn ON “Developer mode” — the switch at the top right. "
            "It is just a switch Chrome asks for until Visaly is in "
            "the Chrome Web Store; you can turn it off again after.",
            "Click “Load unpacked” (top left).",
            folder_step,
            "Visaly opens its set-up page in Chrome: paste the "
            "pairing code below and click Save.",
            "Click “Allow Visaly on employer sites”, then Allow "
            "when Chrome asks. You can turn this off any time.",
        ],
        "honest_limit": "Chrome cannot silently install an unpacked "
                        "extension; these clicks are yours, everything "
                        "else is done for you. The Chrome Web Store "
                        "listing is the only one-click route.",
    }
