#!/usr/bin/env python3
"""Add Visaly to Chrome, one click at a time — as far as Chrome
allows a script to go, and no further.

What this does automatically:
  1. rebuilds the extension bundle (extension/build.py) so it is fresh;
  2. stages it in Downloads (~/Downloads/Visaly-extension; Desktop, then home, only if Downloads cannot be written) that will not move
     when the repo is updated, and verifies the manifest + file list;
  3. copies that folder's path to the clipboard (Mac/Windows/Linux);
  4. opens the person's own Chrome profile (the one they already use,
     chosen once when there are several) at chrome://extensions — never
     a test browser and never Chrome's "which profile?" picker;
  5. prints the clicks only the person can make, one at a time, in
     plain words;
  6. with --check, verifies afterwards whether Chrome has the extension
     (read from Chrome's own profile record) and whether Visaly answers.

What it cannot do, honestly: normal Chrome will not let any script
silently install an unpacked extension into a person's profile. That is
a deliberate Chrome safety rule. The person must click Developer mode ->
Load unpacked -> choose the folder (path already on the clipboard), then
Allow on employer sites. The only silent routes are the Chrome Web Store
(published extension) or an organisation policy on a managed/admin-owned
device — documented in extension/README.md, never used by default and
never a bypass.

--test-profile launches a throwaway Chrome profile with
--load-extension=<staged folder> for a quick look. That is a test
browser, not the candidate's own Chrome: no sign-ins, nothing kept.

Usage:
  python3 scripts/place_extension.py            # stage + open + steps
  python3 scripts/place_extension.py --list-profiles
  python3 scripts/place_extension.py --profile "Profile 1"
  python3 scripts/place_extension.py --check    # verify installed/paired
  python3 scripts/place_extension.py --test-profile
  python3 scripts/place_extension.py --no-open  # stage + steps only
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXTENSION = ROOT / "extension"
FILES = ["manifest.json", "service-worker.js", "core.js", "popup.html",
         "popup.js", "options.html", "options.js", "extension.css",
         "fill.js", "agent.js", "panel.html", "panel.js", "build.json",
         "README.md"] + [f"icons/icon{s}.png" for s in (16, 32, 48, 128)]
NAME = "Visaly form filler"


def system_name(platform=None):
    platform = platform or sys.platform
    if platform == "darwin":
        return "mac"
    if platform.startswith("win"):
        return "windows"
    return "other"


KNOWN_FOLDERS = {
    "downloads": "{374DE290-123F-5829-9164-39C4925E467B}",
    "desktop": "{B4BFCC3A-DB2C-424C-B0D0-7FE99A87C641}",
}


def _registry_folder(guid, environ):
    """Windows known folder (OneDrive-redirected Downloads/Desktop),
    read from User Shell Folders. None when unreadable."""
    try:
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer"
            r"\User Shell Folders")
        value, _kind = winreg.QueryValueEx(key, guid)
    except Exception:
        return None
    value = os.path.expandvars(str(value))
    for name, base in environ.items():
        value = value.replace(f"%{name}%", str(base))
    return Path(value) if value else None


def known_folder(kind, system=None, home=None, environ=None,
                 registry=None):
    system = system or system_name()
    home = Path(home or Path.home())
    environ = os.environ if environ is None else environ
    if system == "windows":
        found = (registry or _registry_folder)(
            KNOWN_FOLDERS[kind], environ)
        if found:
            return Path(found)
        base = environ.get("USERPROFILE")
        home = Path(base) if base else home
    return home / ("Downloads" if kind == "downloads" else "Desktop")


def _writable(folder):
    try:
        folder = Path(folder)
        if folder.is_dir():
            return os.access(folder, os.W_OK)
        parent = folder.parent
        return parent.is_dir() and os.access(parent, os.W_OK)
    except Exception:
        return False


def stage_candidates(system=None, home=None, environ=None, registry=None):
    environ = os.environ if environ is None else environ
    override = environ.get("VISALY_EXTENSION_DIR")
    if override:
        return [Path(override).expanduser()]
    home = Path(home or Path.home())
    return [known_folder("downloads", system, home, environ, registry)
            / "Visaly-extension",
            known_folder("desktop", system, home, environ, registry)
            / "Visaly-extension",
            home / "Visaly-extension"]


def staged_destination(system=None, home=None, environ=None,
                       registry=None, writable=None):
    """Downloads first (most accessible), Desktop next, home last —
    only when the earlier folder cannot be written."""
    writable = writable or _writable
    candidates = stage_candidates(system, home, environ, registry)
    for candidate in candidates:
        if writable(candidate.parent):
            return candidate
    return candidates[-1]


def app_data_candidates(home=None, environ=None):
    """Visaly-extension folders inside Visaly's own data folders —
    older builds staged there, and Chrome may still load from one."""
    environ = os.environ if environ is None else environ
    home = Path(home or Path.home())
    roots = []
    if environ.get("JA_DATA_HOME"):
        roots.append(Path(environ["JA_DATA_HOME"]).expanduser())
    roots.append(home / "job-apply-data")
    found = []
    for root in roots:
        candidate = root / "Visaly-extension"
        if candidate not in found:
            found.append(candidate)
    return found


def known_stage_locations(system=None, home=None, environ=None,
                          registry=None):
    """Every place a Visaly-extension folder may already live, with a
    plain label. Chrome loads an unpacked extension from the exact
    folder it was pointed at, so updating only Downloads leaves a
    home/Desktop/app-data copy — and its broken old script — live
    behind the reload arrow. Staging therefore updates them all."""
    environ = os.environ if environ is None else environ
    if environ.get("VISALY_EXTENSION_DIR"):
        return [("your chosen folder",
                 Path(environ["VISALY_EXTENSION_DIR"]).expanduser())]
    labels = ["Downloads", "Desktop", "your home folder"]
    places = list(zip(labels, stage_candidates(
        system, home, environ, registry)))
    places += [("Visaly's data folder", candidate)
               for candidate in app_data_candidates(home, environ)]
    seen, unique = set(), []
    for label, path in places:
        key = os.path.normcase(str(path))
        if key not in seen:
            seen.add(key)
            unique.append((label, path))
    return unique


def expected_build():
    try:
        return str(json.loads((EXTENSION / "build.json")
                              .read_text("utf-8")).get("build") or "")
    except Exception:
        return ""


def _digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def folder_build(destination):
    """Build stamp of a staged folder, or '' when unreadable."""
    try:
        return str(json.loads((Path(destination) / "build.json")
                              .read_text("utf-8")).get("build") or "")
    except Exception:
        return ""


def folder_hashes_ok(destination):
    """Every staged file byte-identical to the bundled extension."""
    destination = Path(destination)
    try:
        return all((destination / name).is_file()
                   and _digest(destination / name) == _digest(EXTENSION / name)
                   for name in FILES)
    except Exception:
        return False


def staged_builds(locations=None):
    """Proof per known location: exists, build stamp, files current.
    Read-only; labels only in the report, never a home path."""
    places = locations if locations is not None \
        else known_stage_locations()
    expected = expected_build()
    report = []
    for label, path in places:
        path = Path(path)
        exists = path.is_dir()
        build = folder_build(path) if exists else ""
        report.append({
            "where": label, "folder": str(path), "exists": exists,
            "build": build, "expected_build": expected,
            "current": bool(exists and build == expected
                            and folder_hashes_ok(path)),
        })
    return report


def folder_where(staged):
    parent = Path(staged).parent.name
    if parent == "Downloads":
        return "in your Downloads"
    if parent == "Desktop":
        return "on your Desktop"
    return "on your computer"


def quiet_kwargs(system=None):
    """No console window ever, on Windows (build/clipboard helpers
    run from a windowless server and used to flash consoles)."""
    if (system or system_name()) != "windows":
        return {}
    try:
        info = subprocess.STARTUPINFO()
    except AttributeError:
        import types
        info = types.SimpleNamespace(dwFlags=0, wShowWindow=0)
    info.dwFlags |= 0x00000001
    info.wShowWindow = 0
    return {"creationflags": 0x08000000, "startupinfo": info}


def chrome_candidates(system, home=None, environ=None, which=None):
    home = Path(home or Path.home())
    environ = os.environ if environ is None else environ
    which = shutil.which if which is None else which
    if system == "mac":
        places = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                  str(home / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome")]
    elif system == "windows":
        places = [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                  r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"]
        for base in ("LOCALAPPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)"):
            if environ.get(base):
                places.append(str(Path(environ[base]) / "Google" / "Chrome"
                                  / "Application" / "chrome.exe"))
    else:
        places = ["/usr/bin/google-chrome", "/usr/bin/google-chrome-stable",
                  "/usr/bin/chromium", "/usr/bin/chromium-browser"]
    found = which("google-chrome") or which("chrome") or which("chromium")
    if found:
        places.append(found)
    return places


def find_chrome(system=None, exists=None, **kw):
    exists = os.path.exists if exists is None else exists
    for place in chrome_candidates(system or system_name(), **kw):
        if exists(place):
            return place
    return None


def _write_atomic(source, target):
    """One file, replaced whole: Chrome never reads a half-written
    script, and a crash mid-copy leaves the old file intact."""
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".visaly-new")
    shutil.copyfile(source, temporary)
    os.replace(temporary, target)


def _stage_one(destination):
    """Update one Visaly-extension folder in place. Only Visaly's own
    extension files are replaced; anything else the person keeps in
    the folder is left exactly as it is — nothing is deleted."""
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        _write_atomic(EXTENSION / name, destination / name)
    manifest = json.loads((destination / "manifest.json").read_text("utf-8"))
    if manifest.get("name") != NAME or manifest.get("manifest_version") != 3:
        raise OSError("staged manifest is not Visaly's")
    if not folder_hashes_ok(destination):
        raise OSError("staged files do not match the bundled extension")
    return destination


def repair_locations(locations=None, roots=None):
    """Known locations PLUS the exact folder Chrome records loading
    Visaly from — that folder, wherever it is, is the one behind the
    reload arrow. Store-managed copies inside a Chrome profile are
    Chrome's to update and are never written; the repo's own
    extension/ source is never a staging target."""
    places = list(locations if locations is not None
                  else known_stage_locations())
    seen = {os.path.normcase(str(path)) for _label, path in places}
    for hit in installed_in_chrome(roots=roots):
        path = Path(hit.get("path") or "")
        if not str(path) or not path.is_dir():
            continue
        if "Extensions" in path.parts:  # Web Store copy: Chrome's own
            continue
        try:
            if path.resolve() == EXTENSION.resolve():
                continue
        except OSError:
            pass
        key = os.path.normcase(str(path))
        if key not in seen:
            seen.add(key)
            places.append(("the folder Chrome loads Visaly from", path))
    return places


def stage_all(locations=None, roots=None):
    """Update EVERY existing Visaly-extension folder, and make the
    Downloads one when none exists yet. Returns (primary, report):
    primary is the folder the guide points at (Downloads first);
    report proves each location's build and file hashes after."""
    places = repair_locations(locations, roots=roots)
    existing = [(label, path) for label, path in places if Path(path).is_dir()]
    targets = existing or places[:1]
    updated, failures = [], []
    for label, path in targets:
        try:
            _stage_one(path)
            updated.append((label, Path(path)))
        except OSError as error:
            failures.append((label, Path(path), error))
    if not updated:
        raise SystemExit("Visaly could not make the folder. Stopped.") \
            from (failures[0][2] if failures else None)
    # The guide always points at the first writable known folder
    # (Downloads), even when an older copy elsewhere was the live one.
    primary = next((path for _label, path in updated
                    if path == places[0][1]), updated[0][1])
    if not any(path == places[0][1] for _label, path in updated):
        try:
            _stage_one(places[0][1])
            primary = places[0][1]
            updated.insert(0, (places[0][0], primary))
        except OSError:
            pass  # an updated copy exists; the guide names where it is
    report = staged_builds(places)
    for entry in report:
        entry["updated"] = any(str(path) == entry["folder"]
                               for _label, path in updated)
    return primary, report


def stage(destination=None, build=True, runner=None):
    """Rebuild, then update every Visaly-extension folder on this
    computer — Downloads, Desktop, home, Visaly's data folder and
    the exact folder Chrome loads from — each file replaced whole
    and hash-verified, so no stale copy survives behind a reload.
    An explicit destination (tests) updates only that folder."""
    if build:
        (runner or subprocess.run)(
            [sys.executable, str(EXTENSION / "build.py")], check=True,
            capture_output=True, text=True, **quiet_kwargs())
    if destination:
        try:
            return _stage_one(Path(destination))
        except OSError as error:
            raise SystemExit("Visaly could not make the folder. Stopped.") \
                from error
    primary, _report = stage_all()
    return primary


def folder_ready(destination=None):
    """Is the Visaly-extension folder already made and complete?

    Read-only proof for guide Step 1: the folder exists, every file
    is there, and the manifest is Visaly's. Nothing is built, copied
    or downloaded by this check.
    """
    destination = Path(destination or staged_destination())
    try:
        if not destination.is_dir():
            return False
        if any(not (destination / name).is_file() for name in FILES):
            return False
        manifest = json.loads(
            (destination / "manifest.json").read_text("utf-8"))
    except Exception:
        return False
    # A complete but OLD folder is not ready: its script may be the
    # broken one Chrome keeps loading. Build stamp + file hashes
    # must match the bundled extension exactly.
    return (manifest.get("name") == NAME
            and manifest.get("manifest_version") == 3
            and folder_build(destination) == expected_build()
            and folder_hashes_ok(destination))


def show_folder_command(system, destination):
    """Command that reveals the ready folder, selected, in the file
    window (Finder on Mac, File Explorer on Windows). Only ever run
    from the person's explicit "Show me the folder" click."""
    destination = str(destination)
    if system == "mac":
        return ["open", "-R", destination]
    if system == "windows":
        return ["explorer", f"/select,{destination}"]
    return ["xdg-open", str(Path(destination).parent)]


def copy_to_clipboard(text, system=None, runner=None, which=None):
    system = system or system_name()
    which = shutil.which if which is None else which
    runner = runner or subprocess.run
    commands = {"mac": [["pbcopy"]],
                "windows": [["clip"]],
                "other": [["xclip", "-selection", "clipboard"],
                          ["wl-copy"], ["xsel", "--clipboard", "--input"]]}[system]
    for command in commands:
        if which(command[0]):
            try:
                runner(command, input=text, text=True, check=True,
                       capture_output=True, **quiet_kwargs(system))
                return True
            except Exception:
                continue
    return False


def launch_command(chrome, profile_directory=None,
                   url="chrome://extensions"):
    """The exact command that opens one existing Chrome profile.

    The profile switch comes before the page address, on Mac and
    Windows alike, so a running Chrome is told which of its profiles
    the page belongs to instead of asking the person to pick. Callers
    must validate profile_directory against chrome_profiles() first;
    this function never invents one.
    """
    command = [chrome]
    if profile_directory:
        command.append(f"--profile-directory={profile_directory}")
    command.append(url)
    return command


def open_extensions_page(chrome, profile_directory=None, runner=None,
                         url="chrome://extensions"):
    """Open the person's own Chrome at Manage extensions.

    Only ever called from one explicit user action (the portal's
    "Open Manage extensions in my Chrome" button, or a person running
    this script themselves) — never from polling or a status check.
    """
    return (runner or subprocess.Popen)(
        launch_command(chrome, profile_directory, url))


def record_launch(caller, args, url="chrome://extensions",
                  profile_directory=None):
    """Append this launch to Visaly's diagnostics record (time, caller,
    arguments) in the data folder, so a browser window that pops up
    can always be traced to what opened it. Never blocks the launch."""
    try:
        root = Path(os.environ.get("JA_DATA_HOME",
                                   "~/job-apply-data")).expanduser()
        path = root / "chrome-extension-install-session.json"
        try:
            session = json.loads(path.read_text("utf-8"))
            if not isinstance(session, dict):
                session = {}
        except Exception:
            session = {}
        session.setdefault(
            "created_at",
            datetime.now(timezone.utc).isoformat(timespec="seconds"))
        session.setdefault("version", 1)
        session.setdefault("launches", []).append({
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "caller": caller,
            "profile_directory": profile_directory,
            "profile_name": None,
            "url": url,
            "args": [str(a) for a in args],
            "system": system_name(),
        })
        session["launches"] = session["launches"][-50:]
        root.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(session, indent=1) + "\n", "utf-8")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    except Exception:
        pass


def launch_test_profile(chrome, staged, profile=None, runner=None):
    profile = Path(profile or (Path.home() / "Visaly-extension-test-profile"))
    profile.mkdir(parents=True, exist_ok=True)
    (runner or subprocess.Popen)(
        [chrome, f"--user-data-dir={profile}",
         f"--load-extension={staged}", "--no-first-run",
         "chrome://extensions"])
    return profile


def chrome_profile_roots(system=None, home=None, environ=None):
    system = system or system_name()
    home = Path(home or Path.home())
    environ = os.environ if environ is None else environ
    if system == "mac":
        return [home / "Library/Application Support/Google/Chrome"]
    if system == "windows":
        base = environ.get("LOCALAPPDATA")
        if base:
            return [Path(base) / "Google/Chrome/User Data"]
        # A launcher/server environment without LOCALAPPDATA must not
        # make every Chrome profile invisible (picker gone, Chrome
        # refused): fall back to the standard per-user location.
        profile = environ.get("USERPROFILE")
        base_home = Path(profile) if profile else home
        return [base_home / "AppData/Local/Google/Chrome/User Data"]
    return [home / ".config/google-chrome", home / ".config/chromium"]


def _profile_sort_key(directory):
    if directory == "Default":
        return (0, 0)
    match = re.fullmatch(r"Profile (\d+)", directory or "")
    return (1, int(match.group(1))) if match else (2, directory or "")


def chrome_profiles(roots=None):
    """The person's existing Chrome profiles: directory + display name.

    Local State's profile list AND the profile folders on disk are
    merged: a partial info_cache (one entry while three profile
    folders exist) must never hide the other profiles — that hid the
    profile picker and silently opened the wrong profile. Names are
    shown so the person can recognise their profile; email addresses
    and every other field are deliberately never read out, stored or
    returned. Cookies, history and passwords are never touched.
    """
    found = {}
    for root in (roots if roots is not None else chrome_profile_roots()):
        root = Path(root)
        try:
            state = json.loads((root / "Local State").read_text(
                "utf-8", errors="replace"))
            cache = (state.get("profile") or {}).get("info_cache") or {}
        except Exception:
            cache = {}
        for directory, info in cache.items():
            if not isinstance(info, dict) or not _safe_profile_dir(directory):
                continue
            if directory in ("System Profile", "Guest Profile"):
                continue
            if (root / directory).is_dir():
                name = str(info.get("name") or "").strip()[:60]
                found[directory] = {"directory": directory,
                                    "name": name or directory}
        if root.is_dir():
            # Always merge the folders on disk, not only when the
            # cache was empty. A folder-scan profile is labelled by
            # its own Preferences profile name when it has one.
            for prefs in root.glob("*/Preferences"):
                directory = prefs.parent.name
                if not (_safe_profile_dir(directory) and (
                        directory == "Default"
                        or re.fullmatch(r"Profile \d+", directory))):
                    continue
                if directory in found and \
                        found[directory]["name"] != directory:
                    continue
                name = directory
                try:
                    data = json.loads(prefs.read_text(
                        "utf-8", errors="replace"))
                    named = str(((data.get("profile") or {})
                                 .get("name") or "")).strip()[:60]
                    if named:
                        name = named
                except Exception:
                    pass
                found[directory] = {"directory": directory, "name": name}
    return [found[d] for d in sorted(found, key=_profile_sort_key)]


def chrome_picker_info(roots=None):
    """Why Chrome might show its profile chooser, from Local State.

    Names and directories only — never emails. Chrome shows the
    picker on startup when browser.show_profile_picker_on_startup is
    on (the default with several active profiles) and a launch does
    not name a profile; last_active_profiles / last_used say which
    profiles Chrome itself considers current. Missing keys are
    reported as None (unknown), never guessed.
    """
    info = {"show_picker_on_startup": None, "picker_availability": None,
            "last_active": [], "last_used": None}
    for root in (roots if roots is not None else chrome_profile_roots()):
        try:
            state = json.loads((Path(root) / "Local State").read_text(
                "utf-8", errors="replace"))
        except Exception:
            continue
        browser = state.get("browser") or {}
        profile = state.get("profile") or {}
        cache = profile.get("info_cache") or {}
        def named(directory):
            if not _safe_profile_dir(directory):
                return None
            name = str((cache.get(directory) or {}).get("name")
                       or "").strip()[:60]
            return {"directory": directory, "name": name or directory}
        if isinstance(browser.get("show_profile_picker_on_startup"), bool):
            info["show_picker_on_startup"] = \
                browser["show_profile_picker_on_startup"]
        if isinstance(browser.get("profile_picker_availability_on_startup"),
                      int):
            info["picker_availability"] = \
                browser["profile_picker_availability_on_startup"]
        info["last_active"] = [p for p in
                               (named(d) for d in
                                profile.get("last_active_profiles") or [])
                               if p]
        info["last_used"] = named(profile.get("last_used"))
        break
    return info


def _safe_profile_dir(directory):
    return (isinstance(directory, str) and bool(directory)
            and "/" not in directory and "\\" not in directory
            and directory not in (".", "..") and "\x00" not in directory)


def validate_profile(directory, profiles):
    """The enumerated profile matching directory, or None. The only
    values ever passed to Chrome come from this list — never raw input."""
    if not _safe_profile_dir(directory):
        return None
    for profile in profiles or []:
        if profile.get("directory") == directory:
            return profile
    return None


def developer_mode(profile_directory, roots=None):
    """True/False from the profile's own Preferences, None if unreadable.

    Chrome records the Developer mode switch at
    extensions.ui.developer_mode. Read-only; a missing field means
    Chrome has not recorded a choice yet, so we say so (None) instead
    of guessing.
    """
    if not _safe_profile_dir(profile_directory):
        return None
    for root in (roots if roots is not None else chrome_profile_roots()):
        prefs = Path(root) / profile_directory / "Preferences"
        try:
            data = json.loads(prefs.read_text("utf-8", errors="replace"))
        except Exception:
            continue
        ui = ((data.get("extensions") or {}).get("ui") or {})
        if isinstance(ui.get("developer_mode"), bool):
            return ui["developer_mode"]
        return None
    return None


def installed_in_chrome(staged=None, roots=None, profile_directory=None):
    """Read Chrome's own profile record: is our extension installed?

    Looks at each profile's Secure Preferences / Preferences
    extensions.settings for an entry whose path is the staged folder or
    whose manifest name is ours. Read-only; nothing is changed.
    """
    staged = str(Path(staged or staged_destination()))
    hits = []
    for root in (roots if roots is not None else chrome_profile_roots()):
        root = Path(root)
        if not root.is_dir():
            continue
        candidates = sorted(root.glob("*/Secure Preferences")) + \
            sorted(root.glob("*/Preferences"))
        if profile_directory:
            candidates = [p for p in candidates
                          if p.parent.name == profile_directory]
        for prefs in candidates:
            try:
                data = json.loads(prefs.read_text("utf-8", errors="replace"))
            except Exception:
                continue
            settings = (data.get("extensions") or {}).get("settings") or {}
            for ext_id, entry in settings.items():
                if not isinstance(entry, dict):
                    continue
                path = str(entry.get("path") or "")
                manifest = entry.get("manifest") or {}
                if path == staged or manifest.get("name") == NAME:
                    hits.append({"profile": prefs.parent.name, "id": ext_id,
                                 "path": path,
                                 "state": entry.get("state")})
    return hits


def visaly_answering(port=8765, opener=None):
    opener = opener or urllib.request.urlopen
    try:
        with opener(f"http://127.0.0.1:{port}/", timeout=3) as response:
            return response.status < 500
    except Exception:
        return False


def steps(staged, copied, system=None, profile_name=None):
    """The one sequence, in super simple words, one click at a time.

    The same words appear in the portal guide, Settings and the docs.
    The small "Can't see it?" line is help only, never the main step:
    the folder is already copied, so one paste finds it. Only when
    copying failed does that line name where the folder is.
    """
    system = system or system_name()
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
    profile_line = ([f"     Your “{profile_name}” profile opens."]
                    if profile_name else [])
    return [
        "",
        "🧩  Add Visaly to Chrome — one click at a time",
        "",
        "  1. Click “Get the folder ready”. Visaly makes a folder",
        f"     {folder_where(staged)}. It is named Visaly-extension.",
        "     ✓ Your folder is ready.",
        "  2. Click “Open Manage extensions in my Chrome”.",
        *profile_line,
        "  3. Turn ON “Developer mode”. Top right corner.",
        "  4. Click “Load unpacked”. Top left. A window opens.",
        "  5. Click Downloads on the left. Pick the folder named",
        "     Visaly-extension.",
        f"     Click “{select}” one time.",
        f"     {help_line}",
        "  6. Copy the code from the Visaly app. Paste it in",
        "     the extension.",
        "     The Visaly app shows you a code here on this screen.",
        "     The code is in the box below.",
        "     Click “Copy the code”.",
        "     Go to the extension page. Chrome opened it for you.",
        "     Paste the code in the box there. Click “Check and save code”.",
        "  7. Click “Allow Visaly on employer sites”. Then click Allow.",
        "",
        "  Done? Check it worked:",
        "     python3 scripts/place_extension.py --check",
        "  (Windows: py scripts\\place_extension.py --check)",
        "",
    ]

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true",
                        help="check Visaly is in Chrome")
    parser.add_argument("--test-profile", action="store_true",
                        help="open a test Chrome with Visaly in it")
    parser.add_argument("--no-open", action="store_true",
                        help="make the folder and print the steps; "
                             "do not open Chrome")
    parser.add_argument("--stage-dir", type=Path,
                        help="where to make the folder (for testing)")
    parser.add_argument("--list-profiles", action="store_true",
                        help="list your Chrome profiles (names only)")
    parser.add_argument("--profile",
                        help="Chrome profile to open, exactly as listed "
                             "by --list-profiles")
    args = parser.parse_args(argv)
    system = system_name()
    profiles = chrome_profiles()
    if args.list_profiles:
        if not profiles:
            print("No Chrome profiles yet. Open Chrome once, "
                  "then run this again.")
        for profile in profiles:
            print(f"  {profile['name']}  (use: --profile "
                  f"\"{profile['directory']}\")")
        return 0
    chosen = None
    if args.profile:
        chosen = validate_profile(args.profile, profiles)
        if chosen is None:
            print(f"⏳ “{args.profile}” is not one of your Chrome "
                  "profiles. Run with --list-profiles to see them.")
            return 2
    elif len(profiles) == 1:
        chosen = profiles[0]
    staged = stage(args.stage_dir)
    print("✓ Your folder is ready.")
    chrome = find_chrome(system)
    if args.check:
        for entry in staged_builds():
            if entry["exists"]:
                print(f"Folder in {entry['where']}: build "
                      f"{entry['build'] or 'unknown'}"
                      + (" ✓ current" if entry["current"]
                         else f" — old, this app expects "
                              f"{entry['expected_build']}"))
        hits = installed_in_chrome(
            staged,
            profile_directory=chosen['directory'] if chosen else None)
        if hits:
            print("✓ Done. Visaly is in Chrome.")
        else:
            print("Visaly is not in Chrome yet. Do the steps below.")
        print("✓ Visaly is open on this computer."
              if visaly_answering() else
              "Visaly is not open yet. Start Visaly, then paste "
              "your code in Chrome.")
        if not hits:
            print("\n".join(steps(staged, copy_to_clipboard(str(staged), system),
                                  system, chosen["name"] if chosen else None)))
        return 0 if hits else 2
    if not chrome and not args.no_open:
        print("Chrome is not on this computer yet. Install Google "
              "Chrome, then run this again.")
        print("\n".join(steps(staged, copy_to_clipboard(str(staged), system),
                              system, chosen["name"] if chosen else None)))
        return 2
    if args.test_profile:
        record_launch("script: place_extension.py --test-profile",
                      ["--load-extension=.../Visaly-extension"],
                      url="chrome://extensions")
        profile = launch_test_profile(chrome, staged)
        print("🧪 Test Chrome opened. Your own Chrome was not touched.")
        return 0
    if chosen is None and not args.no_open:
        # Fail closed: never launch Chrome without a validated
        # profile — that is what shows the picker / sign-up window.
        if len(profiles) > 1:
            print("👆 You have more than one Chrome profile. Which one do "
                  "you use for job sites? Run again with one of these — "
                  "nothing was opened, so Chrome will not ask you to pick:")
            for profile in profiles:
                print(f"     --profile \"{profile['directory']}\"   "
                      f"({profile['name']})")
        else:
            print("Visaly cannot see your Chrome profile yet. Open "
                  "Chrome yourself once and sign in, then run this "
                  "again. Nothing was opened.")
        return 2
    copied = copy_to_clipboard(str(staged), system)
    if not args.no_open:
        sys.path.insert(0, str(ROOT / "src"))
        from ja import extension_place as _ep
        allowed, _why = _ep.claim_browser_open(
            None, "script: place_extension.py run by hand",
            f"manage-extensions:{chosen['directory']}")
        if not allowed:
            print("Chrome is already opening. Wait a few seconds, "
                  "then look at your Chrome window.")
            print("\n".join(steps(staged, copied, system,
                                  chosen["name"])))
            return 0
        record_launch("script: place_extension.py run by hand",
                      launch_command(
                          chrome, chosen["directory"] if chosen else None)[1:],
                      profile_directory=chosen["directory"] if chosen else None)
        open_extensions_page(
            chrome, chosen["directory"] if chosen else None)
        print("🌐 Chrome is open"
              + (f", in your “{chosen['name']}” profile." if chosen
                 else "."))
    print("\n".join(steps(staged, copied, system,
                          chosen["name"] if chosen else None)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
