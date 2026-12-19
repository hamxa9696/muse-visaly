"""Build Visaly's lightweight desktop app (Mac bundle, Windows icon).

Visaly stays a local server plus this thin window around it — no
Electron, no bundled browser, no second copy of the product:

- Mac: ``build_macos_app`` assembles ``~/Applications/Visaly.app``
  from ``desktop/macos/Visaly.swift`` (a WKWebView wrapper compiled
  with swiftc when the Command Line Tools are present) and the
  ``desktop/macos/Info.plist`` template. The bundle's
  ``visaly-config.json`` records the Visaly folder, its Python and
  its port, so the app can start/check the local server through the
  official launcher. The icon comes from the product's real
  ``web/public/icon-512.png`` (an .icns via sips/iconutil when they
  are there, the PNG itself otherwise).
- Windows: there is no native binary to build; the desktop shortcut
  (wired by install.ps1) runs the official launcher, which opens an
  app-mode Chrome/Edge window (see desktop_launch). This module
  makes the shortcut's ``Visaly.ico`` by embedding that same real
  PNG, and knows how to find Edge and enumerate its profiles when
  Chrome is not there.

When swiftc is missing or compilation fails the Mac bundle is still
created, with a small shell launcher as its executable instead of
the native window. That is deliberate: the person still gets a
double-clickable Visaly.app with the right icon and Dock identity,
and the launcher still opens Visaly in its own app-mode window
through the official, profile-checked launcher — never a bare
browser tab. The build result (and install.sh) says plainly that
this degraded mode is in use and how to get the native window
(install the Xcode Command Line Tools, run install.sh again).

Rebuilding replaces only the app bundle. Candidate data
(~/job-apply-data) lives outside the bundle and is never touched,
so updating Visaly and re-running the installer preserves it. The
new bundle is assembled beside the old one and swapped in only
when complete, so a failed build leaves the working app alone.
"""
import argparse
import json
import os
import plistlib
import re
import shlex
import shutil
import struct
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

DEFAULT_PORT = 8765
APP_NAME = "Visaly.app"
CONFIG_NAME = "visaly-config.json"
ICON_PNG = Path("web") / "public" / "icon-512.png"
SWIFT_SOURCE = Path("desktop") / "macos" / "Visaly.swift"
PLIST_TEMPLATE = Path("desktop") / "macos" / "Info.plist"
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_SAFE_PROFILE = re.compile(r"^(Default|Profile \d+|Person \d+)$")


def repo_root():
    return Path(__file__).resolve().parents[2]


def valid_port(value, default=DEFAULT_PORT):
    """A usable TCP port from config/env, or the default. Never
    raises: a garbled VISALY_PORT must not stop Visaly starting."""
    try:
        port = int(value)
    except (TypeError, ValueError):
        return default
    return port if 1 <= port <= 65535 else default


def dashboard_url(port=DEFAULT_PORT):
    """The one address the desktop window may show: this computer."""
    return f"http://127.0.0.1:{valid_port(port)}"


def mac_app_path(home=None):
    return Path(home or Path.home()) / "Applications" / APP_NAME


def app_config(repo, python, port=DEFAULT_PORT, native=True):
    port = valid_port(port)
    return {"repo": str(repo), "python": str(python), "port": port,
            "url": dashboard_url(port), "native": bool(native)}


# --- icons: the product's real PNG, embedded -------------------------

def png_size(png_bytes):
    """(width, height) of a PNG, or raise ValueError. Only the
    signature and IHDR are read — enough to refuse a wrong file."""
    if len(png_bytes) < 24 or not png_bytes.startswith(_PNG_SIGNATURE):
        raise ValueError("not a PNG file")
    if png_bytes[12:16] != b"IHDR":
        raise ValueError("PNG has no IHDR header")
    width, height = struct.unpack(">II", png_bytes[16:24])
    if not width or not height:
        raise ValueError("PNG has no size")
    return width, height


def ico_bytes(png_bytes):
    """A Windows .ico whose single image is the PNG itself embedded
    (the Vista-and-later PNG-in-ICO form). Windows scales it for
    the shortcut; nothing is redrawn or re-encoded."""
    width, height = png_size(png_bytes)
    header = struct.pack("<HHH", 0, 1, 1)  # reserved, icon, one image
    entry = struct.pack(
        "<BBBBHHII",
        width if width < 256 else 0,   # 0 means 256 (or larger)
        height if height < 256 else 0,
        0,                             # no palette
        0,                             # reserved
        1,                             # colour planes
        32,                            # bits per pixel
        len(png_bytes),
        len(header) + 16)              # image offset
    return header + entry + png_bytes


def write_windows_icon(out, repo=None):
    """Write Visaly.ico from web/public/icon-512.png; return its path."""
    repo = Path(repo) if repo else repo_root()
    source = repo / ICON_PNG
    if not source.is_file():
        raise FileNotFoundError(f"Visaly icon not found: {source}")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(ico_bytes(source.read_bytes()))
    return out


# --- Edge (Windows app-mode fallback when Chrome is absent) ----------

def edge_candidates(system=None, home=None, environ=None, which=None):
    system = system or sys.platform
    home = Path(home or Path.home())
    environ = os.environ if environ is None else environ
    which = shutil.which if which is None else which
    if system == "darwin":
        places = ["/Applications/Microsoft Edge.app/Contents/MacOS/"
                  "Microsoft Edge",
                  str(home / "Applications/Microsoft Edge.app"
                      / "Contents/MacOS/Microsoft Edge")]
    elif system == "win32" or system.startswith("win"):
        places = []
        for base in ("PROGRAMFILES(X86)", "PROGRAMFILES",
                     "LOCALAPPDATA"):
            if environ.get(base):
                places.append(str(Path(environ[base]) / "Microsoft"
                                  / "Edge" / "Application"
                                  / "msedge.exe"))
        places += [r"C:\Program Files (x86)\Microsoft\Edge"
                   r"\Application\msedge.exe",
                   r"C:\Program Files\Microsoft\Edge"
                   r"\Application\msedge.exe"]
    else:
        places = ["/usr/bin/microsoft-edge",
                  "/usr/bin/microsoft-edge-stable"]
    found = which("microsoft-edge") or which("msedge")
    if found:
        places.append(found)
    return places


def find_edge(system=None, exists=None, **kwargs):
    exists = os.path.exists if exists is None else exists
    for place in edge_candidates(system, **kwargs):
        if exists(place):
            return place
    return None


def edge_profile_roots(system=None, home=None, environ=None):
    system = system or sys.platform
    home = Path(home or Path.home())
    environ = os.environ if environ is None else environ
    if system == "darwin":
        return [home / "Library/Application Support/Microsoft Edge"]
    if system == "win32" or system.startswith("win"):
        base = environ.get("LOCALAPPDATA")
        if base:
            return [Path(base) / "Microsoft/Edge/User Data"]
        profile = environ.get("USERPROFILE")
        base_home = Path(profile) if profile else home
        return [base_home / "AppData/Local/Microsoft/Edge/User Data"]
    return [home / ".config/microsoft-edge"]


def edge_profiles(roots=None, system=None, home=None, environ=None):
    """Edge's existing profiles: directory + display name only, read
    from Local State exactly as Chrome profiles are. Emails and
    every other field are never read out or returned."""
    if roots is None:
        roots = edge_profile_roots(system, home, environ)
    found = {}
    for root in roots:
        root = Path(root)
        try:
            state = json.loads((root / "Local State").read_text(
                "utf-8", errors="replace"))
            cache = (state.get("profile") or {}).get("info_cache") or {}
        except Exception:
            cache = {}
        for directory, info in cache.items():
            if not isinstance(info, dict):
                continue
            if not _SAFE_PROFILE.match(str(directory)):
                continue
            if (root / directory).is_dir():
                name = str(info.get("name") or "").strip()[:60]
                found[directory] = {"directory": directory,
                                    "name": name or directory}
        if root.is_dir():
            # Merge folders on disk too: a partial info_cache must
            # not hide a real profile (same rule as Chrome).
            for prefs in root.glob("*/Preferences"):
                directory = prefs.parent.name
                if not _SAFE_PROFILE.match(directory):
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
    return [found[d] for d in sorted(found)]


def app_mode_command(browser, profile_directory, url):
    """The exact app-mode command: one validated existing profile,
    Visaly's own window (--app), never a bare browser launch.

    Fail closed: no profile, an unsafe profile value, or a
    non-localhost address raises instead of opening anything. The
    caller must have validated profile_directory against the
    enumerated profiles of that browser first."""
    if not browser:
        raise ValueError("no browser to open the Visaly window with")
    if not profile_directory or not _SAFE_PROFILE.match(
            str(profile_directory)):
        raise ValueError("no validated browser profile: refusing a "
                         "bare browser launch")
    parsed = urlparse(url or "")
    if (parsed.scheme != "http"
            or parsed.hostname not in ("127.0.0.1", "localhost")):
        raise ValueError(f"desktop window is localhost-only: {url!r}")
    return [str(browser),
            f"--profile-directory={profile_directory}",
            f"--app={url}"]


# --- Mac bundle -------------------------------------------------------

def render_info_plist(template_text, executable="Visaly",
                      icon_file="Visaly.icns"):
    """Fill the Info.plist template and prove the result parses."""
    text = (template_text
            .replace("__VISALY_EXECUTABLE__", executable)
            .replace("__VISALY_ICON_FILE__", icon_file))
    if "__VISALY_" in text:
        raise ValueError("Info.plist template has an unfilled value")
    plistlib.loads(text.encode("utf-8"))  # raises if malformed
    return text


def _run(runner, command):
    """Run a build tool; True only on a clean exit. A tool that
    cannot even start is a build fallback, not a crash."""
    return _run_detail(runner, command)[0]


def _run_detail(runner, command):
    """(clean exit, first compiler/tool error line). The error line
    is surfaced in the installer warning and FALLBACK.txt: a native
    build failure must never be a silent browser fallback (Bit 78:
    a wrong WKWebView property compiled nowhere and nobody saw why).
    """
    try:
        done = runner(command, capture_output=True, text=True,
                      check=False, timeout=180)
    except Exception as error:
        return False, f"{type(error).__name__}: {error}"[:300]
    if getattr(done, "returncode", 1) == 0:
        return True, ""
    text = (getattr(done, "stderr", "") or "") + "\n" + \
        (getattr(done, "stdout", "") or "")
    for line in text.splitlines():
        line = line.strip()
        if line:
            return False, line[:300]
    return False, f"exit {getattr(done, 'returncode', 1)}"


_MACHO_MAGICS = (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe",
                 b"\xfe\xed\xfa\xcf", b"\xfe\xed\xfa\xce",
                 b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca")


def _is_macho(path):
    """Native proof: the compiled executable really is a Mach-O
    binary, not a script or an empty placeholder swiftc left."""
    try:
        with open(path, "rb") as handle:
            return handle.read(4) in _MACHO_MAGICS
    except OSError:
        return False


_ICONSET_SIZES = [(16, "icon_16x16.png"), (32, "icon_16x16@2x.png"),
                  (32, "icon_32x32.png"), (64, "icon_32x32@2x.png"),
                  (128, "icon_128x128.png"),
                  (256, "icon_128x128@2x.png"),
                  (256, "icon_256x256.png"),
                  (512, "icon_256x256@2x.png"),
                  (512, "icon_512x512.png"),
                  (1024, "icon_512x512@2x.png")]


def _make_icns(png, resources, runner, which):
    """Visaly.icns from the real PNG via sips+iconutil, or None when
    either tool is missing/fails (the caller then ships the PNG)."""
    sips, iconutil = which("sips"), which("iconutil")
    if not (sips and iconutil):
        return None
    iconset = resources / "Visaly.iconset"
    iconset.mkdir(parents=True, exist_ok=True)
    try:
        for pixels, name in _ICONSET_SIZES:
            if not _run(runner, [sips, "-z", str(pixels), str(pixels),
                                 str(png), "--out",
                                 str(iconset / name)]):
                return None
            if not (iconset / name).is_file():
                return None
        icns = resources / "Visaly.icns"
        if not _run(runner, [iconutil, "-c", "icns", str(iconset),
                             "-o", str(icns)]):
            return None
        return icns if icns.is_file() and icns.stat().st_size else None
    finally:
        shutil.rmtree(iconset, ignore_errors=True)


def _fallback_launcher(config):
    """Shell executable for a bundle built without swiftc. It hands
    over to the official launcher (VISALY_NO_MAC_APP stops it
    re-opening this very bundle), which starts/checks the server
    and opens Visaly's own app-mode window in the chosen profile —
    or opens nothing and says why. Finder shows no terminal, so a
    failure also raises a plain alert."""
    repo, python = config["repo"], config["python"]
    return (
        "#!/bin/sh\n"
        "# Visaly.app fallback launcher (built without swiftc; see\n"
        "# Contents/Resources/FALLBACK.txt). The official launcher\n"
        "# starts/checks the server and opens Visaly's own window.\n"
        "export PATH=\"$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH:/usr/bin:/bin:/usr/sbin:/sbin\"\n"
        f"export VISALY_PORT={config['port']}\n"
        "export VISALY_NO_MAC_APP=1\n"
        "export PYTHONUTF8=1\n"
        f"PYTHONPATH={shlex.quote(repo + '/src')}"
        "${PYTHONPATH:+:$PYTHONPATH}\n"
        "export PYTHONPATH\n"
        f"cd {shlex.quote(repo)} || exit 1\n"
        f"if ! {shlex.quote(python)} -m ja.desktop_launch; then\n"
        "  /usr/bin/osascript -e 'display alert \"Visaly could not "
        "start\" message \"A report was saved as "
        "visaly-launcher.log in your Visaly data folder. Send that "
        "file for help, or run install.sh in your Visaly folder "
        "again.\" as critical' >/dev/null 2>&1 || true\n"
        "  exit 1\n"
        "fi\n")


_FALLBACK_NOTE = """\
This Visaly.app was built without the native Mac window because
swiftc (the Xcode Command Line Tools) was not available, or the
compile failed, when install.sh ran.

Visaly still opens in its own window through the official
launcher, in your chosen Chrome profile. To get the native
window: install the Command Line Tools (xcode-select --install),
then run install.sh in your Visaly folder again. Your Visaly
data is not in this app and is not touched either way.
"""


def _check_destination(dest):
    if dest.name != APP_NAME:
        raise ValueError(f"desktop app must be named {APP_NAME}: {dest}")
    if dest.is_symlink():
        raise ValueError(f"refusing to replace a symlink: {dest}")
    if dest.exists() and not (dest / "Contents" / "Info.plist").is_file():
        raise ValueError(
            f"{dest} exists and is not a Visaly app bundle; "
            "move it aside and run the installer again")


def build_macos_app(dest=None, repo=None, python=None,
                    port=DEFAULT_PORT, runner=None, which=None,
                    home=None, arch=None):
    """Assemble (or update) ~/Applications/Visaly.app.

    Returns a plain dict: app path, native (compiled window) or
    fallback launcher, icon kind, config, and warnings in words the
    installer prints. Only the bundle is replaced; data elsewhere
    is preserved. Raises ValueError/FileNotFoundError before
    touching anything when the destination or sources are wrong."""
    repo = Path(repo) if repo else repo_root()
    python = str(python or sys.executable)
    dest = Path(dest) if dest else mac_app_path(home)
    runner = runner or subprocess.run
    which = which or shutil.which
    warnings = []

    swift_source = repo / SWIFT_SOURCE
    template = repo / PLIST_TEMPLATE
    icon_png = repo / ICON_PNG
    for needed in (swift_source, template, icon_png):
        if not needed.is_file():
            raise FileNotFoundError(f"Visaly desktop source missing: "
                                    f"{needed}")
    png_size(icon_png.read_bytes())  # refuse a wrong icon early
    _check_destination(dest)

    dest.parent.mkdir(parents=True, exist_ok=True)
    staging = dest.parent / f".{APP_NAME}.staging-{os.getpid()}"
    backup = dest.parent / f".{APP_NAME}.old-{os.getpid()}"
    for leftover in (staging, backup):
        if leftover.is_symlink() or leftover.exists():
            shutil.rmtree(leftover, ignore_errors=True)
    contents = staging / "Contents"
    macos_dir = contents / "MacOS"
    resources = contents / "Resources"
    macos_dir.mkdir(parents=True)
    resources.mkdir(parents=True)

    try:
        # Icon first: its kind is named in Info.plist.
        icns = _make_icns(icon_png, resources, runner, which)
        if icns is not None:
            icon_file, icon_kind = "Visaly.icns", "icns"
        else:
            shutil.copyfile(icon_png, resources / "Visaly.png")
            icon_file, icon_kind = "Visaly.png", "png"
            warnings.append(
                "sips/iconutil were not available, so Visaly.app "
                "uses the PNG icon; macOS may show it less sharply "
                "than a full .icns.")

        # Native window when swiftc is there; shell fallback else.
        executable = macos_dir / "Visaly"
        native = False
        compile_error = ""
        swiftc = which("swiftc")
        if swiftc:
            command = [swiftc, "-O", "-o", str(executable),
                       str(swift_source),
                       "-framework", "Cocoa", "-framework", "WebKit"]
            machine = arch
            if machine is None:
                import platform
                machine = platform.machine()
            if machine in ("arm64", "x86_64"):
                # WKDownload / shouldPerformDownload need 11.3+
                command += ["-target", f"{machine}-apple-macosx11.3"]
            compiled, compile_error = _run_detail(runner, command)
            native = (compiled and executable.is_file()
                      and executable.stat().st_size > 0
                      and _is_macho(executable))
            if not native:
                if compiled and not compile_error:
                    compile_error = ("swiftc exited cleanly but left "
                                     "no native executable")
                warnings.append(
                    "THE NATIVE MAC WINDOW WAS NOT BUILT: swiftc "
                    "could not compile it"
                    + (f" ({compile_error})" if compile_error else "")
                    + ". Visaly.app will open in a browser window "
                    "instead until this is fixed. Send that error "
                    "line for help, then run install.sh again.")
        else:
            compile_error = "swiftc was not found"
            warnings.append(
                "THE NATIVE MAC WINDOW WAS NOT BUILT: swiftc was "
                "not found, so Visaly.app will open in a browser "
                "window instead. Install the Xcode Command Line "
                "Tools (xcode-select --install) and run install.sh "
                "again for the native window.")
        config = app_config(repo, python, port, native=native)
        if not native:
            executable.write_text(_fallback_launcher(config),
                                  encoding="utf-8")
            note = _FALLBACK_NOTE
            if compile_error:
                note += f"\nCompiler error: {compile_error}\n"
            (resources / "FALLBACK.txt").write_text(
                note, encoding="utf-8")
        executable.chmod(0o755)

        (resources / CONFIG_NAME).write_text(
            json.dumps(config, indent=2) + "\n", encoding="utf-8")
        (contents / "Info.plist").write_text(
            render_info_plist(template.read_text("utf-8"),
                              icon_file=icon_file),
            encoding="utf-8")
        (contents / "PkgInfo").write_text("APPL????", encoding="ascii")

        # Ad-hoc signature only (no Developer ID, no notarisation —
        # see docs/DESKTOP-APP.md). Locally built apps are not
        # quarantined; signing keeps the bundle self-consistent.
        codesign = which("codesign")
        if codesign and not _run(
                runner, [codesign, "--force", "--deep", "--sign", "-",
                         str(staging)]):
            warnings.append(
                "Visaly.app could not be ad-hoc signed; it should "
                "still open on this Mac, but macOS may ask you to "
                "confirm the first time.")

        # Swap only now that the new bundle is complete.
        if dest.exists():
            dest.rename(backup)
        try:
            staging.rename(dest)
        except Exception:
            if backup.exists() and not dest.exists():
                backup.rename(dest)  # put the working app back
            raise
        shutil.rmtree(backup, ignore_errors=True)
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    return {"app": str(dest), "native": native, "icon": icon_kind,
            "compile_error": compile_error,
            "config": config, "warnings": warnings,
            "message": f"Visaly app ready: {dest} "
                       f"({'native window' if native else 'fallback launcher'}, "
                       f"{icon_kind} icon). Open Visaly.app — it is "
                       "its own window, not a browser tab."}


def main(argv=None, runner=None, which=None):
    parser = argparse.ArgumentParser(
        prog="ja.desktop_app",
        description="Build Visaly's desktop app pieces.")
    sub = parser.add_subparsers(dest="command", required=True)
    mac = sub.add_parser("build-mac",
                         help="build/update ~/Applications/Visaly.app")
    mac.add_argument("--app", default=None,
                     help="bundle path (default ~/Applications/"
                          "Visaly.app)")
    mac.add_argument("--repo", default=None)
    mac.add_argument("--python", default=None)
    mac.add_argument("--port", type=int, default=DEFAULT_PORT)
    win = sub.add_parser("windows-icon",
                         help="write the shortcut Visaly.ico")
    win.add_argument("--out", required=True)
    win.add_argument("--repo", default=None)
    args = parser.parse_args(argv)

    try:
        if args.command == "build-mac":
            result = build_macos_app(
                dest=args.app, repo=args.repo, python=args.python,
                port=args.port, runner=runner, which=which)
            print(result["message"])
            for warning in result["warnings"]:
                print(f"Note: {warning}")
            print(f"  Open Visaly:  open {result['app']}")
            # Exit 3 = bundle built but NOT native: callers
            # (install.sh, auto-update) must say so plainly and
            # never report a silent browser fallback as success.
            return 0 if result["native"] else 3
        out = write_windows_icon(args.out, repo=args.repo)
        print(f"Visaly shortcut icon ready: {out}")
        return 0
    except (OSError, ValueError) as exc:
        print(f"Visaly desktop app was not built: {exc}",
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
