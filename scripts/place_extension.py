#!/usr/bin/env python3
"""Place the Visaly extension into the candidate's own Chrome — as far as
Chrome allows a script to go, and no further.

What this does automatically:
  1. rebuilds the extension bundle (extension/build.py) so it is fresh;
  2. stages it in a stable folder (~/Visaly-extension) that will not move
     when the repo is updated, and verifies the manifest + file list;
  3. copies that folder's path to the clipboard (Mac/Windows/Linux);
  4. opens Chrome at chrome://extensions;
  5. prints the three clicks only the person can make, in plain words;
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
  python3 scripts/place_extension.py --check    # verify installed/paired
  python3 scripts/place_extension.py --test-profile
  python3 scripts/place_extension.py --no-open  # stage + steps only
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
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
            capture_output=True, text=True)
    destination = Path(destination or (Path.home() / "Visaly-extension"))
    destination.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(EXTENSION / name, target)
    manifest = json.loads((destination / "manifest.json").read_text("utf-8"))
    if manifest.get("name") != NAME or manifest.get("manifest_version") != 3:
        raise SystemExit("Staged extension does not look like Visaly — stopped.")
    missing = [n for n in FILES if not (destination / n).is_file()]
    if missing:
        raise SystemExit(f"Staged extension is missing {missing} — stopped.")
    return destination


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
                       capture_output=True)
                return True
            except Exception:
                continue
    return False


def open_extensions_page(chrome, runner=None):
    """Open Chrome at its extensions page. Chrome may reuse a window."""
    (runner or subprocess.Popen)([chrome, "chrome://extensions"])
    return True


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


def installed_in_chrome(staged=None, roots=None):
    """Read Chrome's own profile record: is our extension installed?

    Looks at each profile's Secure Preferences / Preferences
    extensions.settings for an entry whose path is the staged folder or
    whose manifest name is ours. Read-only; nothing is changed.
    """
    staged = str(Path(staged or (Path.home() / "Visaly-extension")))
    hits = []
    for root in (roots if roots is not None else chrome_profile_roots()):
        root = Path(root)
        if not root.is_dir():
            continue
        for prefs in sorted(root.glob("*/Secure Preferences")) + \
                sorted(root.glob("*/Preferences")):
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


def steps(staged, copied):
    paste = ("The folder path is already copied — just paste it."
             if copied else f"The folder is: {staged}")
    return [
        "",
        "🧩  Add Visaly to your Chrome — three clicks only you can make",
        "    (Chrome does not let any script install an extension silently;",
        "     that is Chrome protecting you. Everything else is done.)",
        "",
        "  1. In the Chrome page that just opened, turn ON",
        "     “Developer mode” (top right).",
        "  2. Click “Load unpacked”.",
        f"  3. Choose the Visaly-extension folder. {paste}",
        "",
        "  Then Visaly opens its set-up page in Chrome:",
        "  pair it (Visaly shows the code), then click",
        "  “Allow Visaly on employer sites” and Allow. That is all.",
        "",
        "  Afterwards, check it worked:",
        "     python3 scripts/place_extension.py --check",
        "  (Windows: py scripts\\place_extension.py --check)",
        "",
    ]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true",
                        help="verify the extension is in Chrome and Visaly answers")
    parser.add_argument("--test-profile", action="store_true",
                        help="throwaway Chrome profile with the extension loaded")
    parser.add_argument("--no-open", action="store_true",
                        help="stage and print steps without opening Chrome")
    parser.add_argument("--stage-dir", type=Path,
                        help="where to stage (default ~/Visaly-extension)")
    args = parser.parse_args(argv)
    system = system_name()
    staged = stage(args.stage_dir)
    print(f"✅ Extension ready in: {staged}")
    chrome = find_chrome(system)
    if args.check:
        hits = installed_in_chrome(staged)
        if hits:
            for hit in hits:
                print(f"✅ In Chrome: profile “{hit['profile']}” "
                      f"(id {hit['id']}, path {hit['path']})")
        else:
            print("⏳ Not in Chrome yet — do the three clicks below.")
        print("✅ Visaly is answering on this computer."
              if visaly_answering() else
              "⏳ Visaly is not answering yet — start it, then pair in Options.")
        if not hits:
            print("\n".join(steps(staged, copy_to_clipboard(str(staged), system))))
        return 0 if hits else 2
    if not chrome and not args.no_open:
        print("⏳ Chrome was not found in the usual places. Install Google "
              "Chrome, then run this again.")
        print("\n".join(steps(staged, copy_to_clipboard(str(staged), system))))
        return 2
    if args.test_profile:
        profile = launch_test_profile(chrome, staged)
        print(f"🧪 Test Chrome opened with the extension loaded "
              f"(throwaway profile {profile}; your own Chrome untouched).")
        return 0
    copied = copy_to_clipboard(str(staged), system)
    if not args.no_open:
        open_extensions_page(chrome)
        print("🌐 Chrome opened at its extensions page.")
    print("\n".join(steps(staged, copied)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
