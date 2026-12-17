"""Official desktop launcher: start Visaly once, open it once.

The supported way to start Visaly from the desktop: the Visaly
shortcut on Windows (scripts/launch_desktop.pyw, wired by
install.ps1), Visaly.app on Mac (built by install.sh), and the
`visaly` command. It exists because a hand-made local launcher that
starts the server and opens Chrome itself bypasses Visaly's launch
record, so when Chrome's profile chooser popped up nobody could
tell who opened it. This launcher:

1. starts the Visaly server only if it is not already answering,
   from the Visaly folder with the source folder on PYTHONPATH —
   the shortcut's working directory (often the Desktop) and the
   parent script's sys.path do NOT reach the server child, which
   used to die instantly and silently under pythonw. The server
   child is hidden on Windows (no console window ever);
2. proves the server answers over HTTP before opening anything;
   if it cannot start, no window opens to a dead page — the
   person gets one plain message naming the saved report file,
   and the failure is recorded in the diagnostics record;
3. records the launch (time + caller) in the canonical diagnostics
   record, like every other browser launch Visaly makes, and
   claims the open single-flight so a double-click or a repeat
   call inside the cooldown opens nothing twice;
4. opens the dashboard exactly once, in Visaly's own desktop
   window, never as a bare browser tab: on Mac, ~/Applications/
   Visaly.app when install.sh built it; otherwise an app-mode
   window (--app=<dashboard>) in the person's chosen Chrome
   profile via a validated --profile-directory, so no profile
   chooser appears. When Chrome is absent, Edge is used the same
   way with its single validated profile. With no validated
   profile it fails closed and opens nothing at all — a bare
   launch is what showed the profile chooser / sign-up window.

Visaly.app itself calls back with --ensure-server-only: start or
check the server, record the launch, open nothing (the app is
already the window). Its fallback shell launcher sets
VISALY_NO_MAC_APP=1 so this launcher never re-opens the bundle it
was started from.

Untracked local launchers (a copied launch_desktop.pyw, a custom
shortcut) are not supported: they do not record launches and may
open Chrome without naming a profile, which is exactly what makes
Chrome ask the person to pick one.
"""
import inspect
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

URL = "http://127.0.0.1:8765"
CALLER = "desktop launcher: open Visaly dashboard"
MAC_CALLER = "Visaly.app (Mac): open Visaly dashboard"
FAILURE_CALLER = "desktop launcher: server failed to start"
LOG_NAME = "visaly-launcher.log"


def repo_root():
    return Path(__file__).resolve().parents[2]


def dashboard_url(environ=None):
    """Dashboard address for the configured port (VISALY_PORT, the
    same knob the server and the desktop app config use)."""
    from . import desktop_app

    environ = os.environ if environ is None else environ
    return desktop_app.dashboard_url(
        desktop_app.valid_port(environ.get("VISALY_PORT")))


def log_path():
    """Launcher log in the canonical data root (same root the launch
    record uses), so the fix report and diagnostics can find it."""
    from . import extension_place

    return extension_place._record_root(None) / LOG_NAME


def _http_answering(url=None):
    """True when something answers HTTP at the dashboard address.
    Any HTTP status counts — the server is up; a refused or timed-out
    connection does not."""
    try:
        with urllib.request.urlopen(url or dashboard_url(),
                                    timeout=0.5) as response:
            return response.status < 500
    except urllib.error.HTTPError:
        return True
    except Exception:
        return False


def _server_env(root=None, base=None, port=None):
    root = Path(root) if root else repo_root()
    env = dict(os.environ if base is None else base)
    src = str(root / "src")
    existing = env.get("PYTHONPATH") or ""
    parts = [p for p in existing.split(os.pathsep) if p]
    if src not in parts:
        parts.insert(0, src)
    env["PYTHONPATH"] = os.pathsep.join(parts)
    env.setdefault("PYTHONUTF8", "1")
    if port is not None:
        env["VISALY_PORT"] = str(port)
    return env


def _start_server(runner=None, root=None, log_file=None, port=None):
    """Start the server child so it can always find Visaly's code,
    wherever the shortcut was clicked from, and so its words land in
    the launcher log instead of vanishing under pythonw."""
    root = Path(root) if root else repo_root()
    log_file = Path(log_file) if log_file else log_path()
    log_file.parent.mkdir(parents=True, exist_ok=True)
    handle = open(log_file, "a", encoding="utf-8", errors="replace")
    handle.write(
        "\n--- Visaly start "
        f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} ---\n")
    handle.flush()
    if sys.platform == "win32":
        from . import desktop
        detached = {"creationflags": 0x00000200 | desktop.NO_WINDOW,
                    "startupinfo": desktop.hidden_startupinfo()}
    else:
        detached = {"start_new_session": True}
    try:
        return (runner or subprocess.Popen)(
            [sys.executable, "-m", "ja.web.app", "--no-browser"],
            cwd=str(root),
            env=_server_env(root, port=port),
            stdin=subprocess.DEVNULL,
            stdout=handle,
            stderr=subprocess.STDOUT,
            close_fds=True, **detached)
    finally:
        handle.close()


def _show_failure(log_file):
    message = ("Visaly could not start. A report was saved: "
               f"{log_file}. Send that file for help.")
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(
                None, message, "Visaly", 0x00000010)
            return message
        except Exception:
            pass
    print(message, file=sys.stderr)
    return message


def _record_failure(log_file, detail):
    try:
        from . import extension_place

        extension_place.record_launch_failure(
            None, FAILURE_CALLER, detail, log_name=Path(log_file).name)
    except Exception:
        pass  # the record is evidence, never a blocker


def _spawn(opener, command, platform=None):
    """Open the desktop window exactly once. On Windows the child
    gets CREATE_NO_WINDOW so no console flashes; SW_HIDE is NOT
    used here — this child is the visible window itself. (The
    server child stays fully hidden; see _start_server.)"""
    platform = platform or sys.platform
    kwargs = {}
    if platform == "win32":
        from . import desktop
        kwargs["creationflags"] = desktop.NO_WINDOW
    if opener is None:
        return subprocess.Popen(
            command, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            close_fds=True, **kwargs)
    # Injected openers in older tests take the command only; ones
    # that accept keywords also see the spawn flags.
    try:
        params = inspect.signature(opener).parameters.values()
        takes_kwargs = any(
            p.kind in (p.VAR_KEYWORD, p.KEYWORD_ONLY) for p in params)
    except (TypeError, ValueError):
        takes_kwargs = False
    if takes_kwargs:
        return opener(command, **kwargs)
    return opener(command)


def _fail_closed(url, browser_name="Chrome"):
    return {"opened": False, "profile": None, "url": url,
            "window": None,
            "error": "Visaly is running, but it did not open "
                     f"{browser_name}: pick your {browser_name} "
                     f"profile first. Open {url} in your own "
                     f"{browser_name}."}


def open_dashboard(opener=None, helper=None, url=None, platform=None,
                   edge_finder=None, edge_profiles_fn=None):
    """Open the dashboard once in Visaly's own app-mode window;
    return how it was opened. Fail closed without a validated
    profile: no bare Chrome/Edge launch, ever."""
    from . import desktop_app, extension_place

    url = url or dashboard_url()
    platform = platform or sys.platform
    helper = helper or extension_place._helper()
    profiles = helper.chrome_profiles()
    chosen = extension_place.choose_profile(None, profiles)
    chrome = helper.find_chrome()

    browser = browser_name = None
    if chrome and chosen:
        browser, browser_name = chrome, "Chrome"
    elif chrome:
        # Chrome is there but no profile is chosen/known: ask,
        # open nothing. (Edge is not substituted here — the
        # person's chosen profile and extension live in Chrome.)
        return _fail_closed(url, "Chrome")
    else:
        # No Chrome: Edge, with its own enumerated profiles. Only
        # a single profile is used silently; several with no
        # choice fails closed exactly like Chrome.
        edge = (edge_finder or desktop_app.find_edge)(platform)
        edge_profiles = (edge_profiles_fn
                         or desktop_app.edge_profiles)(system=platform)
        if not edge or len(edge_profiles) != 1:
            return _fail_closed(url, "Chrome")
        browser, browser_name = edge, "Edge"
        chosen = edge_profiles[0]

    try:
        command = desktop_app.app_mode_command(
            browser, chosen["directory"], url)
    except ValueError:
        return _fail_closed(url, browser_name)
    allowed, _why = extension_place.claim_browser_open(
        None, CALLER, f"dashboard:{chosen['directory']}")
    if not allowed:
        return {"opened": False, "already_open": True,
                "profile": chosen, "url": url, "window": "app",
                "browser": browser_name,
                "error": "Visaly is already opening in its window."}
    _spawn(opener, command, platform=platform)
    extension_place.record_launch(
        None, CALLER, command[1:], url=url,
        profile_directory=chosen["directory"],
        profile_name=chosen.get("name"),
        system=helper.system_name())
    return {"opened": True, "profile": chosen, "url": url,
            "window": "app", "browser": browser_name,
            "command": command}


def _open_mac_app(opener=None, app_path=None, url=None):
    """Open ~/Applications/Visaly.app (its own native/fallback
    window). Single-flight claimed and recorded like every other
    open; no browser profile is involved, so none is needed."""
    from . import desktop_app, extension_place

    url = url or dashboard_url()
    app_path = Path(app_path) if app_path else desktop_app.mac_app_path()
    allowed, _why = extension_place.claim_browser_open(
        None, MAC_CALLER, "dashboard:mac-app")
    if not allowed:
        return {"opened": False, "already_open": True,
                "profile": None, "url": url, "window": "mac-app",
                "app": str(app_path),
                "error": "Visaly is already opening in its window."}
    command = ["/usr/bin/open", str(app_path)]
    _spawn(opener, command, platform="darwin")
    extension_place.record_launch(
        None, MAC_CALLER, command[1:], url=url, system="mac")
    return {"opened": True, "profile": None, "url": url,
            "window": "mac-app", "app": str(app_path),
            "command": command}


def main(answering=None, starter=None, opener=None, helper=None,
         wait_seconds=15, notifier=None, log_file=None, sleeper=None,
         url=None, platform=None, app_path=None, environ=None,
         open_window=True, caller=None):
    """Start the server if needed, prove it answers, then open
    Visaly's desktop window once. If the server cannot start, open
    nothing and say so plainly with the report file's name.

    open_window=False is Visaly.app's --ensure-server-only mode:
    start/check, record, open nothing. On Mac the built Visaly.app
    is preferred over an app-mode browser window, unless a helper
    was injected (tests, explicit browser path) or
    VISALY_NO_MAC_APP is set (the app's own fallback launcher)."""
    from . import desktop_app

    environ = os.environ if environ is None else environ
    url = url or dashboard_url(environ)
    platform = platform or sys.platform
    answering = answering or (lambda: _http_answering(url))
    sleeper = sleeper or time.sleep
    log_file = Path(log_file) if log_file else log_path()
    started = False
    if not answering():
        try:
            if starter:
                proc = starter()
            else:
                from urllib.parse import urlparse
                proc = _start_server(
                    log_file=log_file,
                    port=urlparse(url).port)
        except Exception as exc:  # could not even spawn the child
            detail = f"server process could not be started: {exc}"
            _record_failure(log_file, detail)
            message = (notifier or _show_failure)(log_file)
            return {"opened": False, "started_server": False,
                    "server_ready": False,
                    "error": detail, "message": message,
                    "log": str(log_file), "url": url}
        started = True
        deadline = time.time() + wait_seconds
        exit_code = None
        while not answering():
            if proc is not None and proc.poll() is not None:
                exit_code = proc.poll()
                break
            if time.time() >= deadline:
                break
            sleeper(0.25)
        if not answering():
            if exit_code is not None:
                detail = (f"server stopped at once "
                          f"(exit code {exit_code})")
            else:
                detail = (f"server did not answer within "
                          f"{wait_seconds} seconds")
            _record_failure(log_file, detail)
            message = (notifier or _show_failure)(log_file)
            return {"opened": False, "started_server": started,
                    "server_ready": False,
                    "error": detail, "exit_code": exit_code,
                    "message": message, "log": str(log_file),
                    "url": url}
    if not open_window:
        from . import extension_place
        extension_place.record_launch(
            None, caller or MAC_CALLER, ["--ensure-server-only"],
            url=url, system="mac" if platform == "darwin" else None)
        return {"opened": False, "started_server": started,
                "server_ready": True, "window": "mac-app",
                "log": str(log_file), "url": url}
    bundle = (Path(app_path) if app_path
              else desktop_app.mac_app_path())
    if (platform == "darwin" and helper is None
            and not environ.get("VISALY_NO_MAC_APP")
            and (bundle / "Contents" / "Info.plist").is_file()):
        result = _open_mac_app(opener=opener, app_path=bundle, url=url)
    else:
        result = open_dashboard(opener=opener, helper=helper, url=url,
                                platform=platform)
    if not result.get("opened") and not result.get("already_open"):
        result["message"] = result.get("error")
        print(result["message"], file=sys.stderr)
    result["started_server"] = started
    result["server_ready"] = True
    result["log"] = str(log_file)
    return result


def cli(argv=None):
    """`python -m ja.desktop_launch [--ensure-server-only]`.
    Exit 0 only when the server answers and the window opened (or
    was already opening); the fallback shell launcher and
    Visaly.app rely on that."""
    args = list(sys.argv[1:] if argv is None else argv)
    ensure_only = "--ensure-server-only" in args
    unknown = [a for a in args if a != "--ensure-server-only"]
    if unknown:
        print(f"Unknown option: {unknown[0]}", file=sys.stderr)
        return 2
    result = main(open_window=not ensure_only)
    if ensure_only:
        return 0 if result.get("server_ready") else 1
    return 0 if (result.get("opened")
                 or result.get("already_open")) else 1


if __name__ == "__main__":
    raise SystemExit(cli())
