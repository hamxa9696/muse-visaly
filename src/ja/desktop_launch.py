"""Official desktop launcher: start Visaly once, open it once.

The supported way to start Visaly from a desktop shortcut on Windows
(scripts/launch_desktop.pyw, wired by install.ps1) and Mac/Linux
(`visaly`). It exists because a hand-made local launcher that starts
the server and opens Chrome itself bypasses Visaly's launch record,
so when Chrome's profile chooser popped up nobody could tell who
opened it. This launcher:

1. starts the Visaly server only if it is not already answering,
   from the Visaly folder with the source folder on PYTHONPATH —
   the shortcut's working directory (often the Desktop) and the
   parent script's sys.path do NOT reach the server child, which
   used to die instantly and silently under pythonw;
2. proves the server answers over HTTP before opening anything;
   if it cannot start, no browser opens to a dead page — the
   person gets one plain message naming the saved report file,
   and the failure is recorded in the diagnostics record;
3. records the launch (time + caller) in the canonical diagnostics
   record, like every other browser launch Visaly makes;
4. opens the dashboard exactly once, in the person's chosen Chrome
   profile via a validated --profile-directory when Chrome and a
   chosen/single profile are known, so no profile chooser appears;
   otherwise it falls back to the system default browser, once.

Untracked local launchers (a copied launch_desktop.pyw, a custom
shortcut) are not supported: they do not record launches and may
open Chrome without naming a profile, which is exactly what makes
Chrome ask the person to pick one.
"""
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from datetime import datetime, timezone
from pathlib import Path

URL = "http://127.0.0.1:8765"
CALLER = "desktop launcher: open Visaly dashboard"
FAILURE_CALLER = "desktop launcher: server failed to start"
LOG_NAME = "visaly-launcher.log"


def repo_root():
    return Path(__file__).resolve().parents[2]


def log_path():
    """Launcher log in the canonical data root (same root the launch
    record uses), so the fix report and diagnostics can find it."""
    from . import extension_place

    return extension_place._record_root(None) / LOG_NAME


def _http_answering(url=URL):
    """True when something answers HTTP at the dashboard address.
    Any HTTP status counts — the server is up; a refused or timed-out
    connection does not."""
    try:
        with urllib.request.urlopen(url, timeout=0.5) as response:
            return response.status < 500
    except urllib.error.HTTPError:
        return True
    except Exception:
        return False


def _server_env(root=None, base=None):
    root = Path(root) if root else repo_root()
    env = dict(os.environ if base is None else base)
    src = str(root / "src")
    existing = env.get("PYTHONPATH") or ""
    parts = [p for p in existing.split(os.pathsep) if p]
    if src not in parts:
        parts.insert(0, src)
    env["PYTHONPATH"] = os.pathsep.join(parts)
    env.setdefault("PYTHONUTF8", "1")
    return env


def _start_server(runner=None, root=None, log_file=None):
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
            env=_server_env(root),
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


def open_dashboard(opener=None, helper=None):
    """Open the dashboard once; return how it was opened."""
    from . import extension_place

    helper = helper or extension_place._helper()
    profiles = helper.chrome_profiles()
    chosen = extension_place.choose_profile(None, profiles)
    chrome = helper.find_chrome()
    if not (chrome and chosen):
        # Fail closed: no validated profile, no browser launch at
        # all. A bare launch is what showed the sign-up window.
        return {"opened": False, "profile": None, "url": URL,
                "error": "Visaly is running, but it did not open "
                         "Chrome: pick your Chrome profile first. "
                         f"Open {URL} in your own Chrome."}
    allowed, _why = extension_place.claim_browser_open(
        None, CALLER, f"dashboard:{chosen['directory']}")
    if not allowed:
        return {"opened": False, "already_open": True,
                "profile": chosen, "url": URL,
                "error": "Visaly is already opening in Chrome."}
    if True:
        command = helper.launch_command(
            chrome, chosen["directory"], URL)
        (opener or subprocess.Popen)(command)
        extension_place.record_launch(
            None, CALLER, command[1:], url=URL,
            profile_directory=chosen["directory"],
            profile_name=chosen.get("name"),
            system=helper.system_name())
        return {"opened": True, "profile": chosen, "url": URL}


def main(answering=None, starter=None, opener=None, helper=None,
         wait_seconds=15, notifier=None, log_file=None, sleeper=None):
    """Start the server if needed, prove it answers, then open the
    dashboard once. If the server cannot start, open nothing and
    say so plainly with the report file's name."""
    answering = answering or _http_answering
    sleeper = sleeper or time.sleep
    log_file = Path(log_file) if log_file else log_path()
    started = False
    if not answering():
        try:
            proc = starter() if starter else _start_server(
                log_file=log_file)
        except Exception as exc:  # could not even spawn the child
            detail = f"server process could not be started: {exc}"
            _record_failure(log_file, detail)
            message = (notifier or _show_failure)(log_file)
            return {"opened": False, "started_server": False,
                    "error": detail, "message": message,
                    "log": str(log_file), "url": URL}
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
                    "error": detail, "exit_code": exit_code,
                    "message": message, "log": str(log_file),
                    "url": URL}
    result = open_dashboard(opener=opener, helper=helper)
    if not result.get("opened") and not result.get("already_open"):
        result["message"] = result.get("error")
        print(result["message"], file=sys.stderr)
    result["started_server"] = started
    result["log"] = str(log_file)
    return result


if __name__ == "__main__":
    main()
