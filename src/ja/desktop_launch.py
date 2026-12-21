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
import contextlib
import inspect
import json
import os
import re
import signal
import subprocess
import sys
import threading as _threading
from contextlib import contextmanager as _contextmanager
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


# --- Bit 51: identity, not just "something answered" -------------------
# Live failure VIS-PAIR-PROBE-none-P8765-Ebit50-1-A-: the extension was
# current, but the app answering on 8765 gave no identity — an old
# Visaly server from before the update still held the port, because
# every start path treated any HTTP answer as "Visaly is running" and
# nothing ever stopped it. Now the launcher asks WHO is answering:
# current build (proof), stale Visaly (restart it, only when the
# listening process is verifiably Visaly's own), something else
# (never touched), or nothing (start). After any start/restart the
# new server must prove its build on the identity answer before a
# window opens or an installer says done.

def expected_build(root=None):
    """Build this copy expects the answering server to prove, read
    from the bundled extension stamp (light: no web imports)."""
    root = Path(root) if root else repo_root()
    try:
        return str(json.loads((root / "extension" / "build.json")
                              .read_text("utf-8")).get("build") or "")
    except Exception:
        return ""


def root_hash(root=None):
    import hashlib
    root = Path(root) if root else repo_root()
    return hashlib.sha256(
        str(root.resolve()).encode("utf-8")).hexdigest()[:16]


def _build_number(build):
    found = re.fullmatch(r"bit(\d+)-(\d+)", str(build or "").strip())
    return (int(found.group(1)), int(found.group(2))) if found else None


def _build_at_least(build, expected):
    if build == expected:
        return bool(build)
    seen, want = _build_number(build), _build_number(expected)
    return bool(seen and want and seen >= want)


def _fetch(url, timeout=1.5):
    """(status, text); status None when nothing answered."""
    # Never through a proxy: a corporate/VPN proxy env would send the
    # loopback identity probe off-machine and it would 404/timeout
    # even though Visaly is answering locally (Bit 52 matrix).
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=timeout) as reply:
            return reply.status, reply.read(65536).decode(
                "utf-8", "replace")
    except urllib.error.HTTPError as error:
        try:
            return error.code, error.read(65536).decode(
                "utf-8", "replace")
        except Exception:
            return error.code, ""
    except Exception:
        return None, ""


def probe_server(url=None, fetch=None, expected=None):
    """Who is answering at the dashboard address?

    state: "current" (identity proves the expected build),
    "stale" (Visaly, but old: no identity answer, or an older
    build), "other" (something else — never touched), "down"
    (nothing answered). Carries the seen build and HTTP status so
    messages and diagnostics can name them."""
    url = (url or dashboard_url()).rstrip("/")
    fetch = fetch or _fetch
    expected = expected_build() if expected is None else expected
    status, text = fetch(url + "/api/filler/identity")
    if status is None:
        return {"state": "down", "build": "", "status": None,
                "expected": expected}
    identity = None
    if status == 200:
        try:
            identity = json.loads(text)
        except Exception:
            identity = None
    if (isinstance(identity, dict) and identity.get("app") == "Visaly"
            and isinstance(identity.get("pairing_protocol"), int)):
        build = str(identity.get("extension_build") or "")
        seen_root = str(identity.get("root_hash") or "")
        if seen_root and seen_root != root_hash():
            # Another copy of Visaly (same stamp possible): never
            # restart it; the spare-number fallback handles it.
            return {"state": "other", "build": build,
                    "status": status, "expected": expected,
                    "root_hash": seen_root, "foreign_visaly": True}
        # A NEWER server is never "stale": an older launcher (a stale
        # shortcut, an old installer) must not kill/downgrade it.
        state = "current" if build and _build_at_least(build, expected) \
            else "stale"
        return {"state": state, "build": build, "status": status,
                "expected": expected, "root_hash": seen_root}
    # No identity answer: an older Visaly still shows its front page.
    _page_status, page = fetch(url + "/")
    if re.search(r"<title>\s*Visaly\s*</title>", page or "", re.I):
        return {"state": "stale", "build": "", "status": status,
                "expected": expected}
    return {"state": "other", "build": "", "status": status,
            "expected": expected}


def _run_text(command, runner=None):
    try:
        done = (runner or subprocess.run)(
            command, capture_output=True, text=True, timeout=10)
        return done.stdout or ""
    except Exception:
        return ""


def listener_pids(port, platform=None, runner=None):
    """PIDs listening on the port (Mac lsof, Linux lsof/ss/netstat,
    Windows netstat). Empty when none or unreadable — callers fail
    closed and kill nothing."""
    platform = platform or sys.platform
    port = int(port)
    pids = []
    if platform == "win32":
        out = _run_text(["netstat", "-ano", "-p", "TCP"], runner)
        for line in out.splitlines():
            parts = line.split()
            if (len(parts) >= 5 and parts[0].upper() == "TCP"
                    and parts[3].upper() == "LISTENING"
                    and parts[1].endswith(f":{port}")
                    and parts[4].isdigit()):
                pids.append(int(parts[4]))
        return sorted(set(pids))
    out = _run_text(["lsof", "-nP", f"-iTCP:{port}",
                     "-sTCP:LISTEN", "-t"], runner)
    pids = [int(p) for p in out.split() if p.strip().isdigit()]
    if pids:
        return sorted(set(pids))
    out = _run_text(["ss", "-ltnp"], runner)
    for line in out.splitlines():
        if f":{port} " in line or f":{port}\t" in line:
            pids += [int(p) for p in
                     re.findall(r"pid=(\d+)", line)]
    return sorted(set(pids))


def process_command(pid, platform=None, runner=None):
    """The listening process's command line, for the own-process
    check. Empty when unreadable — then nothing is stopped."""
    platform = platform or sys.platform
    pid = int(pid)
    if platform == "win32":
        return _run_text(
            ["powershell", "-NoProfile", "-Command",
             f"(Get-CimInstance Win32_Process -Filter "
             f"'ProcessId = {pid}').CommandLine"], runner).strip()
    return _run_text(["ps", "-p", str(pid), "-o", "command="],
                     runner).strip()


def is_own_server(command, root=None):
    """True only when the command line is verifiably Visaly's own
    server: this copy's Python running the ja.web.app module, or this
    copy's installed `visaly` entry point. Anything else — any other
    Python under the folder, the launcher itself, a path that merely
    contains "visaly" — is never stopped, however stale the page on
    the port looks."""
    text = str(command or "").replace("\\", "/").lower()
    if not text:
        return False
    root = Path(root) if root else repo_root()
    home = str(root).replace("\\", "/").lower().rstrip("/")
    if not home:
        return False
    # The executable is the first token (quoted when it has spaces).
    if text.startswith('"'):
        executable, _, rest = text[1:].partition('"')
    else:
        executable, _, rest = text.partition(" ")
    executable = executable.strip()
    if not executable.startswith(home + "/"):
        return False
    name = executable.rsplit("/", 1)[-1]
    if name in ("visaly", "visaly.exe"):
        return executable in (home + "/.venv/bin/visaly",
                              home + "/.venv/scripts/visaly.exe")
    if name not in ("python", "python3", "python.exe", "pythonw.exe",
                    "pythonw") and not re.fullmatch(r"python3\.\d+", name):
        return False
    return bool(re.search(r"(?:^|\s)-m\s+ja\.web\.app(?:\s|$)", rest))

def stop_pid(pid, platform=None, runner=None, killer=None):
    """Ask one verified-own process to stop. Graceful first
    (SIGTERM / taskkill without /F); the caller waits for the port
    to clear and only then force-stops a still-listening own pid."""
    platform = platform or sys.platform
    pid = int(pid)
    if pid in (os.getpid(), os.getppid()):
        return False
    try:
        if platform == "win32":
            (runner or subprocess.run)(
                ["taskkill", "/PID", str(pid)],
                capture_output=True, text=True, timeout=10)
        else:
            (killer or os.kill)(pid, signal.SIGTERM)
        return True
    except Exception:
        return False


def force_stop_pid(pid, platform=None, runner=None, killer=None):
    platform = platform or sys.platform
    pid = int(pid)
    if pid in (os.getpid(), os.getppid()):
        return False
    try:
        if platform == "win32":
            (runner or subprocess.run)(
                ["taskkill", "/F", "/PID", str(pid)],
                capture_output=True, text=True, timeout=10)
        else:
            (killer or os.kill)(pid, signal.SIGKILL)
        return True
    except Exception:
        return False


STALE_CLICKS = (
    "Close Visaly completely, then open Visaly again and wait for "
    "its screen. On a Mac: right-click Visaly in the Dock and "
    "click Quit, then open Visaly.app. On Windows: close the "
    "Visaly window, then double-click Visaly on your desktop.")


def _ensure_current_server_one(url=None, starter=None, log_file=None,
                          wait_seconds=15, sleeper=None, probe=None,
                          pids_fn=None, command_fn=None,
                          stopper=None, force_stopper=None,
                          platform=None, root=None,
                          start_if_down=True):
    """The answering server must be THIS build, proven by identity.

    current -> ready as-is. down -> start (unless start_if_down is
    False: installer refresh), then prove. stale -> stop the
    listening process only when every listener is verifiably
    Visaly's own, start fresh, prove. other/unverified -> ready
    False with plain clicks; nothing is killed, nothing opens to
    a stale or foreign page."""
    from urllib.parse import urlparse

    url = (url or dashboard_url()).rstrip("/")
    port = urlparse(url).port or 8765
    sleeper = sleeper or time.sleep
    probe = probe or (lambda: probe_server(url))
    seen = probe()
    result = {"server_ready": False, "started_server": False,
              "restarted_stale": False, "build": seen.get("build"),
              "expected": seen.get("expected"), "state": seen["state"],
              "url": url, "port": port,
              "provenance": {"root": str(Path(root) if root
                                         else repo_root()),
                             "executable": sys.executable}}
    if seen["state"] == "current":
        result["server_ready"] = True
        return result
    if seen["state"] == "other":
        result["error"] = (
            "Something else on this computer is using Visaly's "
            f"number ({port}), so Visaly did not start and nothing "
            "was closed. Close that other program, then open "
            "Visaly again.")
        return result
    if seen["state"] == "stale":
        pids = (pids_fn or (lambda p: listener_pids(p, platform)))(port)
        commands = {pid: (command_fn or
                          (lambda p: process_command(p, platform)))(pid)
                    for pid in pids}
        own = [pid for pid in pids
               if is_own_server(commands.get(pid), root)]
        if not pids or len(own) != len(pids):
            result["error"] = (
                "An old Visaly is still running on this computer "
                "and Visaly could not prove it is safe to restart "
                "it for you. " + STALE_CLICKS)
            return result
        for pid in own:
            (stopper or (lambda p: stop_pid(p, platform)))(pid)

        def wait_down(seconds):
            deadline = time.time() + seconds
            while True:
                if probe()["state"] == "down":
                    return True
                if time.time() >= deadline:
                    return False
                sleeper(0.25)

        stopped = wait_down(8)
        if not stopped:
            for pid in own:
                (force_stopper or
                 (lambda p: force_stop_pid(p, platform)))(pid)
            stopped = wait_down(5)
        if not stopped:
            result["error"] = (
                "The old Visaly on this computer would not stop. "
                + STALE_CLICKS)
            return result
        result["restarted_stale"] = True
    elif not start_if_down:
        result["state"] = "down"
        return result
    # Start fresh, then prove the NEW build by identity — any HTTP
    # answer from an old or foreign process is not proof.
    try:
        if starter:
            proc = starter()
        else:
            proc = _start_server(log_file=log_file, port=port)
    except Exception as exc:
        result["error"] = f"server process could not be started: {exc}"
        return result
    result["started_server"] = True
    deadline = time.time() + wait_seconds
    while True:
        seen = probe()
        if seen["state"] == "current":
            result.update(server_ready=True, build=seen.get("build"),
                          state="current")
            return result
        if proc is not None and proc.poll() is not None:
            result["exit_code"] = proc.poll()
            result["error"] = (f"server stopped at once "
                               f"(exit code {result['exit_code']})")
            return result
        if time.time() >= deadline:
            result["error"] = (
                "Visaly started but did not prove it is the new "
                f"build ({result['expected'] or 'current'}) within "
                f"{wait_seconds} seconds. " + STALE_CLICKS)
            return result
        sleeper(0.25)



ALTERNATE_PORTS = tuple(range(8767, 8777))

# --- Bit 77: one server, newest proven, stale own cleaned up -------
# Live: three servers (builds 51/69/75 on 8799/…/8768); the UI talked
# to the build-51 server, which predates writer/elapsed fields, so
# the profile clock sat at 0:00. Spare-port fallback created new
# servers without ever retiring stale own ones. Now launch scans
# the usual + spare numbers, adopts the newest proven own server,
# and stops older verified-own servers — never foreign, never one
# with a writer child still working.

def server_registry_path():
    from . import extension_place
    return extension_place._record_root(None) / "server-registry.json"


def write_server_registry(url, build, pid=None):
    try:
        from urllib.parse import urlparse
        path = server_registry_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "url": url, "port": urlparse(url).port, "build": build,
            "pid": pid, "root_hash": root_hash(),
            "updated": datetime.now(timezone.utc).isoformat(
                timespec="seconds")}), "utf-8")
    except Exception:
        pass


def child_commands(pid, platform=None, runner=None):
    platform = platform or sys.platform
    if platform == "win32":
        out = _run_text(
            ["powershell", "-NoProfile", "-Command",
             "Get-CimInstance Win32_Process -Filter "
             f"'ParentProcessId = {int(pid)}' | "
             "ForEach-Object { $_.CommandLine }"], runner)
        return [line for line in out.splitlines() if line.strip()]
    out = _run_text(["pgrep", "-P", str(int(pid))], runner)
    return [process_command(int(child), platform, runner)
            for child in out.split() if child.strip().isdigit()]


def _writer_busy(commands):
    return any(re.search(r"\b(codex|claude)\b", str(c).lower())
               for c in commands or [])


def cleanup_stale_servers(keep_port, probe_url=None, pids_fn=None,
                          command_fn=None, stopper=None,
                          force_stopper=None, platform=None, root=None,
                          children_fn=None, sleeper=None,
                          ports=None):
    """Stop verified-own Visaly servers on scanned ports except
    keep_port. Foreign/unverified/busy-writer servers are left
    alone and named in the result."""
    stopped, busy, kept = [], [], []
    sleeper = sleeper or time.sleep
    for port in ports or (8765, *ALTERNATE_PORTS):
        if port == keep_port:
            continue
        url = f"http://127.0.0.1:{port}"
        seen = (probe_url(url) if probe_url else probe_server(url))
        if seen.get("state") not in ("stale", "current"):
            continue
        if seen.get("foreign_visaly"):
            kept.append(port)
            continue
        pids = (pids_fn or (lambda p: listener_pids(p, platform)))(port)
        own = [pid for pid in pids if is_own_server(
            (command_fn or (lambda p: process_command(p, platform)))(pid),
            root)]
        if not pids or len(own) != len(pids):
            kept.append(port)
            continue
        children = []
        for pid in own:
            children += (children_fn(pid) if children_fn
                         else child_commands(pid, platform))
        if _writer_busy(children):
            busy.append(port)
            continue
        for pid in own:
            (stopper or (lambda p: stop_pid(p, platform)))(pid)
        for _ in range(20):
            if (probe_url(url) if probe_url
                    else probe_server(url)).get("state") == "down":
                break
            sleeper(0.25)
        else:
            for pid in own:
                (force_stopper or
                 (lambda p: force_stop_pid(p, platform)))(pid)
        stopped.append(port)
    return {"stopped_ports": stopped, "busy_ports": busy,
            "kept_ports": kept}




def _ensure_current_server_locked(url=None, starter=None, log_file=None,
                          wait_seconds=15, sleeper=None, probe=None,
                          pids_fn=None, command_fn=None,
                          stopper=None, force_stopper=None,
                          platform=None, root=None,
                          start_if_down=True, probe_url=None,
                          starter_port=None):
    """Current-build server, proven — on the usual number if at all
    possible, on a spare number (8767-8776) when the usual number is
    held by a stale Visaly that cannot be proven safe to restart, a
    foreign program, or a server that will not prove its build
    (Bit 52). The extension discovers the spare number by scanning
    the same range and handshaking, and the dashboard opens on the
    number that actually proved itself — so a stuck old process can
    no longer strand a fresh install. Nothing foreign is killed."""
    from urllib.parse import urlparse, urlunparse

    url = (url or dashboard_url()).rstrip("/")
    # Bit 77 scan-adopt-cleanup (skipped for injected single probes):
    # newest proven own server wins wherever it answers; older
    # verified-own servers are retired so no UI can talk to them.
    if probe is None:
        from urllib.parse import urlparse as _parse
        primary_port = _parse(url).port or 8765
        scan_ports = [primary_port] + [p for p in ALTERNATE_PORTS
                                       if p != primary_port]
        probes = {}
        for port in scan_ports:
            candidate = f"http://127.0.0.1:{port}"
            probes[port] = (probe_url(candidate) if probe_url
                            else probe_server(candidate))
        current = [(port, seen) for port, seen in probes.items()
                   if seen.get("state") == "current"
                   and not seen.get("foreign_visaly")]
        if current:
            current.sort(key=lambda item: (
                _build_number(item[1].get("build")) or (0, 0),
                item[0] == primary_port), reverse=True)
            keep_port, keep = current[0]
            cleanup = cleanup_stale_servers(
                keep_port, probe_url=probe_url, pids_fn=pids_fn,
                command_fn=command_fn, stopper=stopper,
                force_stopper=force_stopper, platform=platform,
                root=root, sleeper=sleeper, ports=scan_ports)
            keep_url = f"http://127.0.0.1:{keep_port}"
            write_server_registry(keep_url, keep.get("build"))
            return {"server_ready": True, "started_server": False,
                    "restarted_stale": bool(cleanup["stopped_ports"]),
                    "build": keep.get("build"),
                    "expected": keep.get("expected"),
                    "state": "current", "url": keep_url,
                    "port": keep_port,
                    **({"alternate_port": keep_port,
                        "moved_from_port": primary_port}
                       if keep_port != primary_port else {}),
                    "cleanup": cleanup,
                    "provenance": {"root": str(Path(root) if root
                                               else repo_root()),
                                   "executable": sys.executable}}
    primary_probe = probe or ((lambda: probe_url(url))
                              if probe_url else None)
    primary = _ensure_current_server_one(
        url=url, starter=starter, log_file=log_file,
        wait_seconds=wait_seconds, sleeper=sleeper, probe=primary_probe,
        pids_fn=pids_fn, command_fn=command_fn, stopper=stopper,
        force_stopper=force_stopper, platform=platform, root=root,
        start_if_down=start_if_down)
    if primary.get("server_ready"):
        write_server_registry(primary.get("url") or url,
                              primary.get("build"))
        return primary
    if primary.get("state") == "down" and not start_if_down:
        return primary
    if probe is not None and probe_url is None and starter_port is None:
        return primary  # injected single-number probe (tests): no scan
    parts = urlparse(url)
    primary_port = parts.port or 8765
    for port in ALTERNATE_PORTS:
        if port == primary_port:
            continue
        alt_url = urlunparse(parts._replace(
            netloc=f"{parts.hostname or '127.0.0.1'}:{port}"))
        alt_probe = (lambda u=alt_url: probe_url(u)) if probe_url \
            else (lambda u=alt_url: probe_server(u))
        seen = alt_probe()
        if seen.get("state") in ("other", "stale"):
            continue  # occupied by something we must not disturb
        alt = _ensure_current_server_one(
            url=alt_url,
            starter=(lambda p=port: starter_port(p))
                    if starter_port else None,
            log_file=log_file, wait_seconds=wait_seconds,
            sleeper=sleeper, probe=alt_probe, pids_fn=pids_fn,
            command_fn=command_fn, stopper=stopper,
            force_stopper=force_stopper, platform=platform, root=root,
            start_if_down=True)
        if alt.get("server_ready"):
            write_server_registry(alt.get("url"), alt.get("build"))
            alt["alternate_port"] = port
            alt["moved_from_port"] = primary_port
            alt["primary_error"] = primary.get("error")
            return alt
    return primary



_SERVER_LOCK = _threading.Lock()


@_contextmanager
def _server_launch_lock(timeout=90):
    """One launcher at a time, across processes.

    Two launchers racing used to both probe "down"/"other", both
    start a server, and land on alternate ports. The second now
    waits, then probes again and finds the first one's proven
    server. flock on Mac/Linux, a byte lock on Windows; released
    by the OS if a launcher dies holding it."""
    from . import extension_place

    root = extension_place._record_root(None)
    root.mkdir(parents=True, exist_ok=True)
    handle = open(root / ".server-launch.lock", "a+")  # noqa: SIM115
    deadline = time.time() + timeout
    try:
        while True:
            try:
                if sys.platform == "win32":
                    import msvcrt  # noqa: PLC0415

                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl  # noqa: PLC0415

                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.time() >= deadline:
                    raise TimeoutError(
                        "another Visaly launcher is still starting Visaly")
                time.sleep(0.05)
        yield
    finally:
        handle.close()


def ensure_current_server(url=None, starter=None, log_file=None,
                          wait_seconds=15, sleeper=None, probe=None,
                          pids_fn=None, command_fn=None,
                          stopper=None, force_stopper=None,
                          platform=None, root=None,
                          start_if_down=True, probe_url=None,
                          starter_port=None):
    """ensure_current_server under the cross-process launch lock."""
    try:
        with _SERVER_LOCK, _server_launch_lock():
            return _ensure_current_server_locked(
                url=url, starter=starter, log_file=log_file,
                wait_seconds=wait_seconds, sleeper=sleeper, probe=probe,
                pids_fn=pids_fn, command_fn=command_fn,
                stopper=stopper, force_stopper=force_stopper,
                platform=platform, root=root,
                start_if_down=start_if_down, probe_url=probe_url,
                starter_port=starter_port)
    except OSError as error:
        if not isinstance(error, TimeoutError):
            # Lock file itself unusable (read-only data folder): fall
            # back to the unlocked path rather than never starting.
            return _ensure_current_server_locked(
                url=url, starter=starter, log_file=log_file,
                wait_seconds=wait_seconds, sleeper=sleeper, probe=probe,
                pids_fn=pids_fn, command_fn=command_fn,
                stopper=stopper, force_stopper=force_stopper,
                platform=platform, root=root,
                start_if_down=start_if_down, probe_url=probe_url,
                starter_port=starter_port)
        from urllib.parse import urlparse

        url = (url or dashboard_url()).rstrip("/")
        return {"server_ready": False, "started_server": False,
                "restarted_stale": False, "build": None,
                "expected": expected_build(root), "state": "busy",
                "url": url, "port": urlparse(url).port or 8765,
                "error": f"Visaly is already starting ({error}). "
                         "Wait a moment, then open Visaly again."}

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
    # One env normalization for every entry point (Bit 75): a GUI
    # launch's minimal PATH must not hide writers/git/node from the
    # server or anything it starts.
    try:
        from . import hosts as _hosts
        env["PATH"] = _hosts.augmented_path(env)
    except Exception:
        pass
    if not env.get("HOME") and sys.platform != "win32":
        env["HOME"] = str(Path.home())
    env.setdefault("LANG", "en_US.UTF-8")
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
    if sys.platform == "win32" and os.environ.get("JA_NO_NOTIFY") != "1":
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(
                None, message, "Visaly", 0x00000010)
            return message
        except Exception:
            pass
    print(message, file=sys.stderr)
    return message


def _show_open_failure(message, platform=None):
    """Open failures must be visible even under pythonw, where
    stderr goes nowhere."""
    if ((platform or sys.platform) == "win32"
            and os.environ.get("JA_NO_NOTIFY") != "1"):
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


def _release_claim(key):
    """Give the single-flight claim back after a failed spawn, so
    an immediate retry is not told "already opening" for a window
    that never opened. Guarded: the record is never a blocker."""
    try:
        from . import extension_place

        with extension_place._OPEN_LOCK, extension_place._FileLock(None):
            session, _existed = extension_place.ensure_session(None)
            (session.get("last_open") or {}).pop(key, None)
            extension_place._save_session(None, session)
    except Exception:
        pass


def _spawn_proof(proc, wait_seconds=0.6):
    """Proof after spawn: a process that exits nonzero at once did
    not open a window. Exit 0 (Chrome handing off to its running
    copy) or still running is opened. Returns an error or None."""
    poll = getattr(proc, "poll", None)
    if not callable(poll):
        return None
    deadline = time.time() + wait_seconds
    while True:
        code = poll()
        if code is not None:
            return None if code == 0 else f"exit code {code}"
        if time.time() >= deadline:
            return None
        time.sleep(0.05)


def _open_failed(url, browser_name, detail):
    return {"opened": False, "profile": None, "url": url,
            "window": None, "browser": browser_name,
            "error": "Visaly is running, but its window did not "
                     f"open in {browser_name} ({detail}). "
                     "Click Visaly again to retry, or open "
                     f"{url} in your own browser."}


def _fail_closed(url, browser_name="Chrome", reason="profile"):
    if reason == "no-browser":
        error = ("Visaly is running, but Chrome and Edge are not "
                 "on this computer, so its window cannot open. "
                 "Install Google Chrome or Microsoft Edge, then "
                 f"click Visaly again. Or open {url} in your "
                 "own browser.")
    elif reason == "edge-profiles":
        error = ("Visaly is running, but Edge has more than one "
                 "profile and Visaly will not guess which one. "
                 "Install Google Chrome and add Visaly there, "
                 f"or open {url} in your own Edge profile.")
    else:
        error = ("Visaly is running, but it did not open "
                 f"{browser_name}: pick your {browser_name} "
                 f"profile first. Open {url} in your own "
                 f"{browser_name}.")
    return {"opened": False, "profile": None, "url": url,
            "window": None, "error": error}


def _choose_profile_dialog(profiles, platform=None, runner=None):
    """Ask which Chrome profile, natively, before any window opens.

    The picker inside the dashboard is unreachable when the
    dashboard itself needs a profile to open (Windows, Mac
    fallback): ask here instead, once, and remember the answer.
    Returns the picked profile dict or None (cancelled/unavailable).
    Only enumerated name + directory are shown, never an email."""
    if os.environ.get("JA_NO_NOTIFY") == "1":
        return None  # automation/CI: never block on a native picker
    platform = platform or sys.platform
    labels = [f"{p['name']} — {p['directory']}" for p in profiles]
    picked = None
    try:
        if platform == "darwin":
            items = ", ".join(
                '"' + label.replace("\\", "\\\\").replace('"', '\\"')
                + '"' for label in labels)
            script = (
                'choose from list {' + items + '} with title "Visaly" '
                'with prompt "Which Chrome profile do you use for '
                'job sites? Visaly opens that one." '
                'OK button name "Use this profile" '
                'cancel button name "Cancel"')
            done = (runner or subprocess.run)(
                ["/usr/bin/osascript", "-e", script],
                capture_output=True, text=True, timeout=300)
            answer = (done.stdout or "").strip()
            if done.returncode == 0 and answer in labels:
                picked = profiles[labels.index(answer)]
        elif platform.startswith("win"):
            import tkinter as tk  # noqa: PLC0415

            root = tk.Tk()
            root.title("Visaly — pick your Chrome profile")
            root.attributes("-topmost", True)
            chosen_label = tk.StringVar(value=labels[0])
            tk.Label(root, text="Which Chrome profile do you use "
                     "for job sites?\nVisaly opens that one.",
                     justify="left").pack(padx=16, pady=(14, 8),
                                          anchor="w")
            for label in labels:
                tk.Radiobutton(root, text=label, value=label,
                               variable=chosen_label).pack(
                                   padx=16, anchor="w")
            result = {}

            def use():
                result["label"] = chosen_label.get()
                root.destroy()

            buttons = tk.Frame(root)
            buttons.pack(padx=16, pady=14, anchor="e")
            tk.Button(buttons, text="Cancel",
                      command=root.destroy).pack(side="right", padx=4)
            tk.Button(buttons, text="Use this profile",
                      command=use).pack(side="right", padx=4)
            root.mainloop()
            if result.get("label") in labels:
                picked = profiles[labels.index(result["label"])]
    except Exception:
        return None
    return picked


def open_dashboard(opener=None, helper=None, url=None, platform=None,
                   edge_finder=None, edge_profiles_fn=None,
                   chooser=None):
    """Open the dashboard once in Visaly's own app-mode window;
    return how it was opened. Fail closed without a validated
    profile: no bare Chrome/Edge launch, ever. Several profiles
    with none chosen asks natively here — the in-dashboard picker
    cannot be reached until a profile opens the dashboard."""
    from . import desktop_app, extension_place

    url = url or dashboard_url()
    platform = platform or sys.platform
    helper = helper or extension_place._helper()
    profiles = helper.chrome_profiles()
    chosen = extension_place.choose_profile(None, profiles)
    chrome = helper.find_chrome()
    if chrome and not chosen and len(profiles) > 1:
        picked = (chooser or _choose_profile_dialog)(
            profiles, platform)
        if picked is not None:
            chosen = helper.validate_profile(
                picked.get("directory"), profiles)
            if chosen:
                extension_place.remember_profile(None, chosen)

    browser = browser_name = None
    if chrome and chosen:
        browser, browser_name = chrome, "Chrome"
    elif chrome:
        # Chrome is there but no profile is chosen/known: the
        # native picker was cancelled, or no profile is visible.
        # Open nothing bare. (Edge is not substituted here — the
        # person's chosen profile and extension live in Chrome.)
        return _fail_closed(url, "Chrome")
    else:
        # No Chrome: Edge, with its own enumerated profiles. Only
        # a single profile is used silently; several with no
        # choice fails closed exactly like Chrome.
        edge = (edge_finder or desktop_app.find_edge)(platform)
        edge_profiles = (edge_profiles_fn
                         or desktop_app.edge_profiles)(system=platform)
        if not edge:
            return _fail_closed(url, "Chrome", reason="no-browser")
        if len(edge_profiles) != 1:
            return _fail_closed(url, "Edge", reason="edge-profiles")
        browser, browser_name = edge, "Edge"
        chosen = edge_profiles[0]

    try:
        command = desktop_app.app_mode_command(
            browser, chosen["directory"], url)
    except ValueError:
        return _fail_closed(url, browser_name)
    claim_key = f"dashboard:{chosen['directory']}"
    allowed, _why = extension_place.claim_browser_open(
        None, CALLER, claim_key)
    if not allowed:
        return {"opened": False, "already_open": True,
                "profile": chosen, "url": url, "window": "app",
                "browser": browser_name,
                "error": "Visaly is already opening in its window."}
    try:
        proof_error = _spawn_proof(_spawn(opener, command,
                                          platform=platform))
    except Exception as exc:
        proof_error = str(exc) or exc.__class__.__name__
    if proof_error:
        _release_claim(claim_key)
        _record_failure(log_path(), f"window open failed: {proof_error}")
        return _open_failed(url, browser_name, proof_error)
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
    try:
        proof_error = _spawn_proof(_spawn(opener, command,
                                          platform="darwin"))
    except Exception as exc:
        proof_error = str(exc) or exc.__class__.__name__
    if proof_error:
        _release_claim("dashboard:mac-app")
        _record_failure(log_path(), f"window open failed: {proof_error}")
        failed = _open_failed(url, "Visaly.app", proof_error)
        failed["window"] = "mac-app"
        failed["app"] = str(app_path)
        return failed
    extension_place.record_launch(
        None, MAC_CALLER, command[1:], url=url, system="mac")
    return {"opened": True, "profile": None, "url": url,
            "window": "mac-app", "app": str(app_path),
            "command": command}


def main(answering=None, starter=None, opener=None, helper=None,
         wait_seconds=15, notifier=None, log_file=None, sleeper=None,
         url=None, platform=None, app_path=None, environ=None,
         open_window=True, caller=None, probe=None, pids_fn=None,
         command_fn=None, stopper=None, force_stopper=None):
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
    sleeper = sleeper or time.sleep
    log_file = Path(log_file) if log_file else log_path()
    started = False
    ensured = None
    if answering is None and not environ.get("VISALY_NO_UPDATE_CHECK"):
        # Bit 67: check for an update on launch (offline-safe, never
        # blocks opening); apply before the server starts only when
        # the person opted into automatic updates in Settings.
        if open_window:  # never inside --ensure-server-only: the Mac
            try:         # app kills a slow launcher, and killing an
                from . import selfupdate  # update mid-merge corrupts
                selfupdate.maybe_update_on_launch()
            except Exception as error:
                # Bit 84: named in the launcher log, never silent.
                # (Log itself unwritable: opening must not block.)
                with contextlib.suppress(OSError):
                    with open(log_file, "a", encoding="utf-8") as log:
                        log.write("Update check on open failed: "
                                  f"{error}\n")
    if answering is None:
        # Bit 51: identity proof, stale own server restarted. The
        # injected-answering path below stays for older tests.
        ensured = ensure_current_server(
            url=url, starter=starter, log_file=log_file,
            wait_seconds=wait_seconds, sleeper=sleeper, probe=probe,
            pids_fn=pids_fn, command_fn=command_fn, stopper=stopper,
            force_stopper=force_stopper, platform=platform)
        started = bool(ensured.get("started_server"))
        if ensured.get("server_ready") and ensured.get("url"):
            url = ensured["url"]  # spare number that proved itself
        if not ensured.get("server_ready"):
            detail = ensured.get("error") or "Visaly could not start."
            _record_failure(log_file, detail)
            message = (notifier or _show_failure)(log_file)
            return {"opened": False, "started_server": started,
                    "server_ready": False,
                    "restarted_stale": ensured.get("restarted_stale"),
                    "build": ensured.get("build"),
                    "expected": ensured.get("expected"),
                    "error": detail, "message": message,
                    "exit_code": ensured.get("exit_code"),
                    "log": str(log_file), "url": url}
        answering = lambda: True  # noqa: E731 - proven current above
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
                "url": (ensured or {}).get("url") or url,
                "restarted_stale": bool(
                    ensured and ensured.get("restarted_stale")),
                "build": ensured.get("build") if ensured else None,
                "expected": ensured.get("expected") if ensured else None,
                "log": str(log_file)}
    bundle = (Path(app_path) if app_path
              else desktop_app.mac_app_path())
    if (platform == "darwin" and helper is None
            and not (ensured and ensured.get("alternate_port"))
            and not environ.get("VISALY_NO_MAC_APP")
            and (bundle / "Contents" / "Info.plist").is_file()):
        result = _open_mac_app(opener=opener, app_path=bundle, url=url)
    else:
        result = open_dashboard(opener=opener, helper=helper, url=url,
                                platform=platform)
    if not result.get("opened") and not result.get("already_open"):
        result["message"] = result.get("error")
        _show_open_failure(result["message"], platform)
    result["started_server"] = started
    result["server_ready"] = True
    result["restarted_stale"] = bool(
        ensured and ensured.get("restarted_stale"))
    result["build"] = ensured.get("build") if ensured else None
    result["expected"] = ensured.get("expected") if ensured else None
    result["log"] = str(log_file)
    return result


def refresh_server(url=None, **kwargs):
    """Installer/update path (Bit 51): if a Visaly server is
    running, it must be this build — a stale own server is stopped
    and restarted, then the new build is proven by identity. If
    nothing is running, nothing is started here; opening Visaly
    starts it. Prints one plain proof line either way."""
    result = ensure_current_server(url=url, start_if_down=False,
                                   **kwargs)
    build = result.get("build") or result.get("expected") or "current"
    if result.get("server_ready"):
        verb = ("Restarted the old Visaly. The new Visaly"
                if result.get("restarted_stale")
                else "Visaly")
        where = (f" on number {result['alternate_port']} (the usual "
                 "number was held by an old copy)"
                 if result.get("alternate_port") else "")
        print(f"✓ {verb} is answering{where} and proved build "
              f"{build} at {result.get('url')}.")
        return 0
    if result.get("state") == "down":
        print("Visaly is not running yet. It will start, and prove "
              f"build {build}, when you open it.")
        return 0
    print(result.get("error") or "Visaly could not be refreshed.",
          file=sys.stderr)
    return 1



def self_test(probe_url=None, url=None):
    """End-to-end pairing handshake proof without the code (Bit 52):
    scan the usual + spare numbers, name who answers each (current /
    stale Visaly / foreign / down) with build and provenance. The
    pairing code is never read, sent, or printed."""
    from urllib.parse import urlparse, urlunparse

    base = (url or dashboard_url()).rstrip("/")
    parts = urlparse(base)
    ports = [parts.port or 8765] + [p for p in ALTERNATE_PORTS
                                    if p != (parts.port or 8765)]
    rows = []
    for port in ports:
        target = urlunparse(parts._replace(
            netloc=f"{parts.hostname or '127.0.0.1'}:{port}"))
        seen = probe_url(target) if probe_url else probe_server(target)
        rows.append({"port": port, "url": target,
                     "state": seen.get("state"),
                     "build": seen.get("build") or "",
                     "status": seen.get("status")})
    current = [r for r in rows if r["state"] == "current"]
    import ja as _ja
    ja_file = str(Path(_ja.__file__).resolve())
    provenance_ok = ja_file.startswith(
        str((repo_root() / "src").resolve()))
    return {"ok": bool(current) and provenance_ok,
            "provenance_ok": provenance_ok, "ja_file": ja_file,
            "expected": expected_build(),
            "root": str(repo_root()), "executable": sys.executable,
            "answering": current[0] if current else None,
            "ports": rows}


def cli(argv=None):
    """`python -m ja.desktop_launch [--ensure-server-only |
    --refresh-server]`. Exit 0 only when the server proves the
    current build and the window opened (or was already opening);
    the fallback shell launcher and Visaly.app rely on that."""
    args = list(sys.argv[1:] if argv is None else argv)
    ensure_only = "--ensure-server-only" in args
    refresh = "--refresh-server" in args
    selftest = "--self-test" in args
    unknown = [a for a in args
               if a not in ("--ensure-server-only", "--refresh-server",
                            "--self-test")]
    if unknown:
        print(f"Unknown option: {unknown[0]}", file=sys.stderr)
        return 2
    if selftest:
        report = self_test()
        for row in report["ports"]:
            if row["state"] != "down":
                print(f"Number {row['port']}: {row['state']}"
                      + (f" build {row['build']}" if row["build"]
                         else "")
                      + (f" (HTTP {row['status']})"
                         if row["status"] else ""))
        print(f"Visaly copy: {report['root']}")
        print(f"Python: {report['executable']}")
        print(f"Code loaded from: {report['ja_file']}"
              + ("" if report["provenance_ok"] else
                 "  <-- NOT this copy's src (stale package shadowing)"))
        if report["ok"]:
            print("✓ Pairing handshake proof: build "
                  f"{report['answering']['build']} answering at "
                  f"{report['answering']['url']}.")
            return 0
        print("No current Visaly answered. Open Visaly, then run "
              "this again.", file=sys.stderr)
        return 1
    if refresh:
        return refresh_server()
    result = main(open_window=not ensure_only)
    if ensure_only:
        if result.get("server_ready") and result.get("url"):
            print(result["url"])  # proven URL (may be a spare port)
        return 0 if result.get("server_ready") else 1
    return 0 if (result.get("opened")
                 or result.get("already_open")) else 1


if __name__ == "__main__":
    raise SystemExit(cli())
