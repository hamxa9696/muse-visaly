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


def stage(destination=None, build=True, runner=None):
    """Rebuild, then copy the extension to a stable folder and verify it."""
    if build:
        (runner or subprocess.run)(
            [sys.executable, str(EXTENSION / "build.py")], check=True,
            capture_output=True, text=True, **quiet_kwargs())
    choices = ([Path(destination)] if destination
               else stage_candidates())
    last_error = None
    for choice in choices:
        try:
            choice.mkdir(parents=True, exist_ok=True)
            for name in FILES:
                target = choice / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(EXTENSION / name, target)
            destination = choice
            break
        except OSError as error:  # Downloads unwritable: try Desktop
            last_error = error
    else:
        raise SystemExit("Visaly could not make the folder. Stopped.") \
            from last_error
    manifest = json.loads((destination / "manifest.json").read_text("utf-8"))
    if manifest.get("name") != NAME or manifest.get("manifest_version") != 3:
        raise SystemExit("Visaly could not make the folder. Stopped.")
    missing = [n for n in FILES if not (destination / n).is_file()]
    if missing:
        raise SystemExit("Visaly could not make the folder. Stopped.")
    return destination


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
    return (manifest.get("name") == NAME
            and manifest.get("manifest_version") == 3)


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
    (runner or subprocess.Popen)(
        launch_command(chrome, profile_directory, url))
    return True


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
        return [Path(base) / "Google/Chrome/User Data"] if base else []
    return [home / ".config/google-chrome", home / ".config/chromium"]


def _profile_sort_key(directory):
    if directory == "Default":
        return (0, 0)
    match = re.fullmatch(r"Profile (\d+)", directory or "")
    return (1, int(match.group(1))) if match else (2, directory or "")


def chrome_profiles(roots=None):
    """The person's existing Chrome profiles: directory + display name.

    Read from Local State's profile list only. Names are shown so the
    person can recognise their profile; email addresses and every other
    field are deliberately never read out, stored or returned. Cookies,
    history and passwords are never touched.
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
            if (root / directory).is_dir():
                name = str(info.get("name") or "").strip()[:60]
                found[directory] = {"directory": directory,
                                    "name": name or directory}
        if not found and root.is_dir():
            # No readable Local State: fall back to profile folders that
            # carry a Preferences file, named by folder only.
            for prefs in root.glob("*/Preferences"):
                directory = prefs.parent.name
                if _safe_profile_dir(directory) and (
                        directory == "Default"
                        or re.fullmatch(r"Profile \d+", directory)):
                    found.setdefault(directory, {"directory": directory,
                                                 "name": directory})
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
        "     Paste the code in the box there. Click Save.",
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
