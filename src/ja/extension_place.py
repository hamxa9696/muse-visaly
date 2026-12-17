"""Portal-triggered extension placement (dashboard button).

The candidate follows one guided sequence in Visaly — the same words
everywhere: get the Visaly folder ready (Step 1, explicit: Visaly
makes a folder named Visaly-extension on the person's own computer;
nothing downloads, nothing uploads) -> choose your Chrome profile
(only when you have several, asked once before anything opens) ->
Developer mode on -> Load unpacked -> choose the folder named
Visaly-extension -> pair -> Allow on employer sites -> done. Visaly
stages/builds the extension, copies its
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
list. Chrome opens ONLY from one explicit button — "Open Manage extensions
in my Chrome" — exactly once per click on it. Preparing, polling,
checking again, auto-advance, re-entering the screen and server
restarts never open Chrome; the launch record is kept on disk so that
stays true across restarts, and doubles as safe diagnostics.
"""
import importlib.util
import json
import os
import re
import subprocess
import threading
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[2]
STORE_HOSTS = {"chromewebstore.google.com"}
_STORE_PATH = re.compile(r"^/detail/[a-z0-9-]+/[a-z]{32}/?$")
_OPEN_LOCK = threading.Lock()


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


def _record_root(folder=None):
    """The ONE folder holding the profile choice + launch record.

    Every entry point must agree on it — portal (candidate folder or
    none before a profile exists), app start (no folder), walker
    (candidate folder), the place_extension script and the desktop
    launcher (JA_DATA_HOME or ~/job-apply-data). Candidate folders
    live at <data root>/candidates/<slug>, so they map back up to
    the data root; anything else passed explicitly (tests) is used
    as-is. Before this, records were split between the candidate
    folder and the data root, so diagnostics could honestly say
    "0 launches, no record file" while launches sat elsewhere.
    """
    env = os.environ.get("JA_DATA_HOME")
    if env:
        return Path(env).expanduser()
    if folder is not None:
        folder = Path(folder)
        if folder.parent.name == "candidates":
            return folder.parent.parent
        return folder
    from .db import data_root
    return data_root()


def _choice_path(folder=None):
    return _record_root(folder) / "chrome-profile-choice.json"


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


def _session_path(folder=None):
    return _record_root(folder) / "chrome-extension-install-session.json"


def _legacy_session_paths(folder=None):
    """Where older versions kept the record (candidate folder)."""
    if folder is None:
        return []
    legacy = Path(folder) / "chrome-extension-install-session.json"
    return [legacy] if legacy != _session_path(folder) else []


def _load_session(folder=None):
    """Install-session record kept on disk: chosen profile + every
    explicit Chrome launch. Survives portal and server restarts, so
    re-entering the guide can never look like a fresh start that
    reopens Chrome. Profile names/directories and launch arguments
    only — never emails, cookies or history."""
    merged = {"launches": [], "launch_failures": []}
    seen = set()
    for path in [_session_path(folder)] + _legacy_session_paths(folder):
        try:
            data = json.loads(path.read_text("utf-8"))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        for key in ("created_at", "version", "chosen_directory"):
            if merged.get(key) is None and data.get(key) is not None:
                merged[key] = data[key]
        for launch in data.get("launches") or []:
            if not isinstance(launch, dict):
                continue
            marker = (launch.get("at"), launch.get("caller"),
                      json.dumps(launch.get("args") or []))
            if marker not in seen:
                seen.add(marker)
                merged["launches"].append(launch)
        for failure in data.get("launch_failures") or []:
            if isinstance(failure, dict):
                merged["launch_failures"].append(failure)
    merged["launches"].sort(key=lambda item: item.get("at") or "")
    merged["launch_failures"].sort(key=lambda item: item.get("at") or "")
    return merged


def ensure_session(folder=None):
    """Create the launch record if it does not exist yet.

    Returns (session, existed_before). Creating it on first sight —
    status, diagnostics, prepare, any launch — means "0 launches"
    always means "none recorded since <created_at>", never "the
    file was missing so we cannot tell". Survives server stops.
    """
    path = _session_path(folder)
    existed = path.is_file()
    session = _load_session(folder)
    if not existed or not session.get("created_at"):
        session.setdefault(
            "created_at",
            datetime.now(timezone.utc).isoformat(timespec="seconds"))
        session.setdefault("version", 1)
        _save_session(folder, session)
    return session, existed


def _save_session(folder, session):
    try:
        path = _session_path(folder)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(session, indent=1) + "\n", "utf-8")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    except Exception:
        pass  # the record is evidence, never a blocker


def diagnostics(folder=None, profiles=None, chosen=None, helper=None):
    """Safe text the person can copy and send if Chrome still asks
    them to pick a profile: profile names/directories, the chosen
    one, every launch Visaly made (time + exact arguments) and the
    system. No emails, cookies, history or page addresses."""
    helper = helper or _helper()
    profiles = helper.chrome_profiles() if profiles is None else profiles
    chosen = choose_profile(folder, profiles) if chosen is None else chosen
    session, existed = ensure_session(folder)
    lines = [
        "Visaly Chrome extension install — diagnostics",
        f"System: {helper.system_name()}",
        f"Chrome found: {bool(helper.find_chrome())}",
        "Chrome profiles Visaly can see (name — directory):",
    ]
    lines += [f"  {p['name']} — {p['directory']}" for p in profiles] \
        or ["  (none found)"]
    lines.append("Chosen profile: " + (
        f"{chosen['name']} — {chosen['directory']}" if chosen
        else "not chosen yet"))
    picker = {}
    if hasattr(helper, "chrome_picker_info"):
        try:
            picker = helper.chrome_picker_info() or {}
        except Exception:
            picker = {}
    if isinstance(picker, dict) and picker:
        show = picker.get("show_picker_on_startup")
        lines.append("Chrome profile chooser on startup: " + (
            "on" if show is True else "off" if show is False
            else "not recorded by Chrome"))
        active = picker.get("last_active") or []
        if active:
            lines.append("Chrome last-active profiles: " + ", ".join(
                f"{p['name']} — {p['directory']}" for p in active
                if isinstance(p, dict)))
        last_used = picker.get("last_used")
        if isinstance(last_used, dict):
            lines.append("Chrome last-used profile: "
                         f"{last_used['name']} — "
                         f"{last_used['directory']}")
    lines.append(f"Launch record: {_session_path(folder)}")
    if existed:
        lines.append("Launch record kept since: "
                     f"{session.get('created_at') or 'unknown'}")
    else:
        lines.append("Launch record was missing; created now. Launches "
                     "before now — or by other programs or local "
                     "launchers Visaly does not control — are not in "
                     "this record.")
    launches = session.get("launches") or []
    lines.append(f"Times Visaly opened a browser: {len(launches)}")
    for launch in launches[-15:]:
        lines.append(
            f"  {launch.get('at')} caller={launch.get('caller') or 'unknown'} "
            f"profile={launch.get('profile_directory')} "
            f"page={launch.get('url')} "
            f"arguments={' '.join(launch.get('args') or [])}")
    failures = session.get("launch_failures") or []
    lines.append(f"Times Visaly could not start: {len(failures)}")
    for failure in failures[-5:]:
        lines.append(
            f"  {failure.get('at')} caller={failure.get('caller') or 'unknown'} "
            f"detail={failure.get('detail')} report={failure.get('log_name')}")
    lines.append("No email addresses, cookies or history are in this text.")
    return "\n".join(lines)


def _scrub_arg(arg):
    """Launch arguments are evidence, not a leak: keep flags, shorten
    paths to their last part, drop page addresses except Visaly's own
    localhost and chrome://extensions."""
    arg = str(arg)
    if arg.startswith(("http://127.0.0.1", "chrome://")):
        return arg
    if arg.startswith(("http://", "https://")):
        return "<web page>"
    if "=" in arg and ("/" in arg or "\\" in arg):
        flag, _, value = arg.partition("=")
        return f"{flag}=.../{Path(value).name}"
    if "/" in arg or "\\" in arg:
        return f".../{Path(arg).name}"
    return arg


def record_launch(folder, caller, args, url=None, profile_directory=None,
                  profile_name=None, system=None):
    """Record EVERY browser launch Visaly makes, anywhere, with time,
    caller and scrubbed arguments — so if a browser window pops up,
    the diagnostics settle whether Visaly opened it and what did.
    Never blocks the launch it records."""
    try:
        with _OPEN_LOCK:
            session, _existed = ensure_session(folder)
            launch = {
                "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "caller": caller,
                "profile_directory": profile_directory,
                "profile_name": profile_name,
                "url": url if url and (url.startswith("chrome://")
                                       or "127.0.0.1" in url) else
                       ("<web page>" if url else None),
                "args": [_scrub_arg(a) for a in (args or [])],
                "system": system,
            }
            session.setdefault("launches", []).append(launch)
            session["launches"] = session["launches"][-50:]
            _save_session(folder, session)
            return launch
    except Exception:
        return None


def record_launch_failure(folder, caller, detail, log_name=None):
    """Record a start that failed (server never answered), so the
    diagnostics show it instead of silence. Detail is our own plain
    words plus an exit code — never page addresses or user data.
    Never blocks the caller."""
    try:
        with _OPEN_LOCK:
            session, _existed = ensure_session(folder)
            failure = {
                "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "caller": caller,
                "detail": str(detail)[:300],
                "log_name": log_name,
            }
            session.setdefault("launch_failures", []).append(failure)
            session["launch_failures"] = session["launch_failures"][-20:]
            _save_session(folder, session)
            return failure
    except Exception:
        return None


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
        "folder_ready": bool(helper.folder_ready(staged))
                        if hasattr(helper, "folder_ready") else False,
        "folder_name": staged.name,
        "folder_where": "on your computer",
        "chrome_found": bool(helper.find_chrome()),
        "honest_limit": "Chrome makes you click these yourself. "
                        "Visaly does everything else.",
    }
    session, _existed = ensure_session(folder)
    launches = session.get("launches") or []
    value["launch_count"] = len(launches)
    value["last_launch"] = launches[-1] if launches else None
    value["diagnostics"] = diagnostics(folder, profiles, chosen, helper)
    value["guide"] = guide_state(value)
    return value


GUIDE_STEPS = ("prepare", "profile", "developer", "load", "folder",
               "pair", "allow", "done")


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
        "prepare": store or installed or bool(value.get("folder_ready")),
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


def _pairing(folder):
    try:
        from .web import handoff  # pairing code, profile or no profile

        return {"port": handoff.PORT, "code": handoff.token(folder)}
    except Exception:
        return None


def _steps(system, staged, copied):
    """The one sequence, in super simple words. The small
    "Can't see it?" line is help only, never the main step."""
    if system == "mac":
        select = "Select"
        help_line = ("Can't see it? Press Cmd+Shift+G, then Cmd+V, "
                     "then Return." if copied else
                     "Can't see it? Press Cmd+Shift+G, type "
                     f"{staged}, then press Return.")
    else:
        select = "Select Folder"
        help_line = ("Can't see it? Press Ctrl+V in the bottom box, "
                     "then Enter." if copied else
                     "Can't see it? Type this in the bottom box, "
                     f"then Enter: {staged}")
    return [
        "Click “Get the folder ready”. Visaly makes a folder on your "
        "computer. It is named Visaly-extension. "
        "✓ Your folder is ready.",
        "Click “Open Manage extensions in my Chrome”.",
        "Turn ON “Developer mode”. Top right corner.",
        "Click “Load unpacked”. Top left. A window opens.",
        "Pick the folder named Visaly-extension. "
        f"Click “{select}” one time. {help_line}",
        "The Visaly app shows you a code here on this screen. The code is in the box below. Click “Copy the code”. Go to the extension page. Chrome opened it for you. Paste the code in the box there. Click Save.",
        "Click “Allow Visaly on employer sites”. Then click Allow.",
    ]

def prepare(folder, profile_directory=None):
    """Stage/build, copy the folder path, hand back the pairing code.

    This NEVER opens Chrome. It is safe to call from the start button,
    the profile cards, the pairing step and the folder step, as often
    as needed — the browser only opens from open_manage_extensions(),
    behind the one explicit button.
    """
    helper = _helper()
    profiles = helper.chrome_profiles()
    if profile_directory is not None:
        chosen = helper.validate_profile(profile_directory, profiles)
        if chosen is None:
            return {"mode": "choose-profile", "opened": False,
                    "needs_profile_choice": True,
                    "chrome_profiles": profiles,
                    "error": "Pick one of these profiles."}
        remember_profile(folder, chosen)
        session = _load_session(folder)
        session["chosen_directory"] = chosen["directory"]
        _save_session(folder, session)
    else:
        chosen = choose_profile(folder, profiles)
    if chosen is None and len(profiles) > 1:
        return {"mode": "choose-profile", "opened": False,
                "needs_profile_choice": True,
                "chrome_profiles": profiles}
    url = store_url(folder)
    chrome = helper.find_chrome()
    if url:
        return {"mode": "store", "store_url": url, "opened": False,
                "chosen_profile": chosen,
                "steps": ["Click “Open Visaly in the Chrome Web Store”.",
                          "Click “Add to Chrome”. Then click "
                          "“Add extension”.",
                          "The Visaly app shows you a code here on this screen. The code is in the box below. Click “Copy the code”. Go to the extension page. Chrome opened it for you. Paste the code in the box there. Click Save.",
                          "Click “Allow Visaly on employer sites”. "
                          "Then click Allow."],
                "pairing": _pairing(folder)}
    staged = helper.stage()
    copied = helper.copy_to_clipboard(str(staged))
    system = helper.system_name()
    return {
        "mode": "unpacked", "opened": False,
        "chrome_found": bool(chrome), "chosen_profile": chosen,
        "chrome_profiles": profiles, "system": system,
        "staged_folder": str(staged),
        "folder_ready": bool(helper.folder_ready(staged))
                        if hasattr(helper, "folder_ready") else False,
        "folder_name": staged.name,
        "folder_where": "on your computer", "path_copied": copied,
        "pairing": _pairing(folder),
        "steps": _steps(system, staged, copied),
        "honest_limit": "Chrome makes you click these yourself. "
                        "Visaly does everything else.",
    }


def place(folder, profile_directory=None, **_ignored):
    """Backwards-compatible name for prepare(). It used to open
    Chrome, which is exactly what kept popping the profile picker up
    again and again; now it never opens anything."""
    return prepare(folder, profile_directory=profile_directory)


def open_manage_extensions(folder, opener=None, explicit=False,
                           caller="portal button: Open Manage extensions"):
    """Open Manage extensions in the chosen profile — once.

    The ONLY portal path that launches Chrome, and only when the
    person clicked the one explicit button (explicit=True, set by
    that button's endpoint and nothing else). Each such click opens
    Chrome exactly once, targeted at the validated chosen profile so
    a running Chrome needs no picker and no sign-in. Every launch is
    recorded on disk for diagnostics.
    """
    if not explicit:
        return {"opened": False,
                "error": "Chrome opens only from the “Open Manage "
                         "extensions in my Chrome” button."}
    helper = _helper()
    profiles = helper.chrome_profiles()
    chosen = choose_profile(folder, profiles)
    if chosen is None and len(profiles) > 1:
        return {"mode": "choose-profile", "opened": False,
                "needs_profile_choice": True,
                "chrome_profiles": profiles}
    chrome = helper.find_chrome()
    if not chrome:
        return {"opened": False, "chrome_found": False,
                "error": "Chrome is not on this computer yet. "
                         "Install Chrome first."}
    url = store_url(folder) or "chrome://extensions"
    if not store_url(folder):
        staged = helper.stage()
        helper.copy_to_clipboard(str(staged))
    directory = (chosen or {}).get("directory")
    args = helper.launch_command(chrome, directory, url)
    helper.open_extensions_page(chrome, directory, runner=opener, url=url)
    launch = record_launch(folder, caller, args[1:], url=url,
                           profile_directory=directory,
                           profile_name=(chosen or {}).get("name"),
                           system=helper.system_name())
    session = _load_session(folder)
    session["chosen_directory"] = directory
    _save_session(folder, session)
    return {"opened": True, "chosen_profile": chosen, "url": url,
            "launch": launch,
            "launch_count": len(session["launches"])}


def copy_folder_path(folder=None):
    """Re-copy the staged folder path (the clipboard may have been
    overwritten since prepare). Never opens Chrome or a file window;
    revealing the folder happens only from the explicit
    "Show me the folder" button (show_folder)."""
    helper = _helper()
    staged = helper.stage()
    copied = helper.copy_to_clipboard(str(staged))
    return {"copied": copied, "staged_folder": str(staged), "opened": False}


def prepare_folder(folder=None, helper=None):
    """Guide Step 1: make the Visaly-extension folder, visibly.

    Stages + verifies the folder on the person's own computer and
    copies its path. Nothing downloads from the internet and nothing
    uploads; Chrome never opens. Failure is one short line the guide
    shows with a retry, never a paragraph or a traceback.
    """
    helper = helper or _helper()
    try:
        staged = helper.stage()
        ready = (bool(helper.folder_ready(staged))
                 if hasattr(helper, "folder_ready") else True)
        if not ready:
            raise RuntimeError("folder incomplete")
    except Exception:
        return {"folder_ready": False, "opened": False,
                "error": "Visaly could not make the folder. "
                         "Try again, or copy the help report."}
    copied = helper.copy_to_clipboard(str(staged))
    return {"folder_ready": True, "opened": False,
            "staged_folder": str(staged), "folder_name": staged.name,
            "folder_where": "on your computer",
            "path_copied": copied, "pairing": _pairing(folder)}


def show_folder(folder=None, explicit=False, runner=None, helper=None):
    """Reveal the ready folder in Finder/File Explorer, selected.

    Only from the person's explicit "Show me the folder" click, so
    they can see the folder exists before Load unpacked asks for it.
    Recorded in launch diagnostics like every window Visaly opens.
    """
    if not explicit:
        return {"opened": False,
                "error": "The folder window opens only from the "
                         "“Show me the folder” button."}
    helper = helper or _helper()
    staged = Path.home() / "Visaly-extension"
    ready = (bool(helper.folder_ready(staged))
             if hasattr(helper, "folder_ready") else staged.is_dir())
    if not ready:
        return {"opened": False, "folder_ready": False,
                "error": "Get the folder ready first."}
    system = helper.system_name()
    command = helper.show_folder_command(system, staged)
    (runner or subprocess.Popen)(command)
    launch = record_launch(
        folder, "portal button: Show me the folder", command[1:],
        system=system)
    return {"opened": True, "folder_ready": True,
            "staged_folder": str(staged), "launch": launch}
