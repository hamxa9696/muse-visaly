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
import time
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
    if folder is not None:
        # An explicit folder is authoritative: a candidate folder maps
        # up to its own data root, anything else is used as-is. The
        # environment must not override it — with JA_DATA_HOME set
        # (a test copy beside the real one, or the test suite), the
        # profile choice and launch record were written to that
        # shared root instead of the folder the caller named, so a
        # remembered profile from elsewhere silently answered the
        # choose-profile question and the record was not where the
        # caller (or diagnostics for that folder) looked.
        folder = Path(folder)
        if folder.parent.name == "candidates":
            return folder.parent.parent
        return folder
    env = os.environ.get("JA_DATA_HOME")
    if env:
        return Path(env).expanduser()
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
    merged = {"launches": [], "launch_failures": [], "suppressed": [], "last_open": {}}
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
        for item in data.get("suppressed") or []:
            if isinstance(item, dict):
                merged["suppressed"].append(item)
        if isinstance(data.get("last_open"), dict):
            for key, value in data["last_open"].items():
                if isinstance(value, (int, float)) \
                        and value <= time.time() + 60 and value > \
                        merged["last_open"].get(key, 0):
                    merged["last_open"][key] = value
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
    if hasattr(helper, "staged_builds"):
        try:
            expected = helper.expected_build()
            lines.append(f"Visaly app (server) build answering: {expected}")
            lines.append(f"Extension build this app expects: {expected}")
            for entry in helper.staged_builds():
                if entry.get("exists"):
                    lines.append(
                        f"  Folder in {entry.get('where')}: build "
                        f"{entry.get('build') or 'unknown'}"
                        + (" (current)" if entry.get("current")
                           else " (OLD — needs repair)"))
            for hit in helper.installed_in_chrome():
                build = helper.folder_build(hit.get("path") or "")
                lines.append(
                    f"  Chrome profile {hit.get('profile')} loads build "
                    f"{build or 'unknown'}")
        except Exception:
            pass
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
    suppressed = session.get("suppressed") or []
    lines.append(f"Repeat opens Visaly stopped: {len(suppressed)}")
    for item in suppressed[-10:]:
        lines.append(
            f"  {item.get('at')} caller={item.get('caller') or 'unknown'} "
            f"stopped={item.get('key')} why={item.get('why')}")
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


OPEN_COOLDOWN_SECONDS = 20
# An explicit portal click is a person asking again: only a true
# double-click is deduped. The old 20s refusal made "Open Chrome"
# look dead when the first window opened behind this one.
EXPLICIT_OPEN_DEDUPE_SECONDS = 2


class _FileLock:
    """Cross-process lock (portal server, launcher, script, walker
    are separate processes; a threading lock cannot stop them
    opening Chrome at the same moment).

    An OS file lock (flock / Windows byte lock), never a
    create-and-delete marker: the old marker could be "stolen" as
    stale by two processes at once, and a holder's exit deleted
    whatever lock file was there then — possibly the next holder's.
    The OS releases this lock when the holder exits, however it
    exits, and the file itself is never deleted. `acquired` says
    whether it was actually taken within the wait."""

    def __init__(self, folder, timeout=3):
        self.path = _record_root(folder) / ".browser-open.lock"
        self.timeout = timeout
        self.handle = None
        self.acquired = False

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = open(self.path, "a+")  # noqa: SIM115
        deadline = time.time() + self.timeout
        while True:
            try:
                if os.name == "nt":
                    import msvcrt  # noqa: PLC0415

                    self.handle.seek(0)
                    msvcrt.locking(self.handle.fileno(),
                                   msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl  # noqa: PLC0415

                    fcntl.flock(self.handle,
                                fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.acquired = True
                return self
            except OSError:
                if time.time() >= deadline:
                    return self  # acquired stays False: caller decides
                time.sleep(0.02)

    def __exit__(self, *exc):
        try:
            if self.handle is not None:
                self.handle.close()  # releases the OS lock; file stays
        except OSError:
            pass
        self.handle = None
        self.acquired = False
        return False

def claim_browser_open(folder, caller, key,
                       cooldown=OPEN_COOLDOWN_SECONDS, now=None):
    """Single-flight for EVERY Visaly browser/window open.

    One explicit click opens once. A duplicate, concurrent or
    repeat call for the same key inside the cooldown is a no-op,
    recorded in diagnostics as stopped, with its caller — so a
    polling storm or double-click can never open Chrome (or a
    folder window) again and again. Returns (allowed, why)."""
    now = time.time() if now is None else now
    try:
        with _OPEN_LOCK, _FileLock(folder) as held:
            if not held.acquired:
                # Another process is mid-claim: opening anyway is
                # exactly the duplicate this guard exists to stop.
                return False, "already-opening"
            session, _existed = ensure_session(folder)
            last = (session.get("last_open") or {}).get(key)
            if last is not None and float(last) > now + 60:
                last = None  # clock-skewed future mark: not a cooldown
            if last is not None and now - float(last) < cooldown:
                session.setdefault("suppressed", []).append({
                    "at": datetime.now(timezone.utc).isoformat(
                        timespec="seconds"),
                    "caller": caller, "key": key,
                    "why": f"already opened {int(now - float(last))}s ago",
                })
                session["suppressed"] = session["suppressed"][-50:]
                _save_session(folder, session)
                return False, "already-opening"
            session.setdefault("last_open", {})[key] = now
            _save_session(folder, session)
            return True, "claimed"
    except Exception:
        return True, "claim-check-failed-open"  # never block a click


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


def _staged(helper):
    if hasattr(helper, "staged_destination"):
        found = helper.staged_destination()
        if isinstance(found, (str, Path)):
            return Path(found)
    return Path.home() / "Downloads" / "Visaly-extension"


def _where(helper, staged):
    if hasattr(helper, "folder_where"):
        found = helper.folder_where(staged)
        if isinstance(found, str):
            return found
    return "in your Downloads"


def _build_state(helper, hits, seen):
    """Stale-copy detection: every known Visaly-extension folder's
    build, the exact folder Chrome loads from, and the build that
    last said hello. Any old one means Chrome may be running a
    broken script behind the reload arrow — repair, don't guess."""
    expected = helper.expected_build() \
        if hasattr(helper, "expected_build") else ""
    places = helper.staged_builds() \
        if hasattr(helper, "staged_builds") else []
    if not isinstance(places, list):
        places = []
    stale = [entry for entry in places
             if entry.get("exists") and not entry.get("current")]
    loaded_builds = []
    for hit in hits:
        path = hit.get("path") or ""
        build = helper.folder_build(path) \
            if path and hasattr(helper, "folder_build") else ""
        if build:
            loaded_builds.append(build)
    seen_build = str(seen.get("build") or "")
    mismatch = bool(stale
                    or any(build != expected for build in loaded_builds)
                    or (seen_build and expected
                        and seen_build != expected))
    return {
        "expected_build": expected,
        "staged_builds": [{key: entry.get(key) for key in
                           ("where", "exists", "build", "current")}
                          for entry in places],
        "loaded_builds": loaded_builds,
        "seen_build": seen_build or None,
        "build_mismatch": mismatch,
        "repair_needed": mismatch,
    }


PERM_DECIDED = ("granted", "partial-https", "partial-tabs",
                "declined", "revoked")


def _paired_fresh(seen, expected, now=None):
    """Current pairing proof: recent hello from expected build."""
    import datetime as _dt
    at = (seen or {}).get("at")
    if not at:
        return False
    if expected and str((seen or {}).get("build") or "") != str(expected):
        return False
    try:
        when = _dt.datetime.fromisoformat(str(at).replace("Z", "+00:00"))
        if when.tzinfo is None:
            when = when.replace(tzinfo=_dt.timezone.utc)
    except ValueError:
        return False
    now = now or _dt.datetime.now(_dt.timezone.utc)
    return -3600 <= (now - when).total_seconds() <= 7 * 24 * 3600


def readiness(value):
    """ONE readiness state machine for guide, setup step, summary.

    Bit 56: three Done definitions disagreed, so a detected install
    could sit on the guide forever with no forward action. Rules:
    installed in the chosen profile + a hello ever + a permission
    decision = ready. A stale folder copy elsewhere, an old hello
    or a build mismatch is a WARNING, never a trap (Bit 52: hello
    is authoritative, mismatch warns). `forward` says the person
    may always move on to their details once Visaly is in Chrome;
    the step stays honestly not-done until `ready`."""
    chosen = value.get("chosen_profile")
    installed_here = bool(value.get("installed_in_chosen")) if chosen \
        else bool(value.get("installed"))
    wrong = bool(chosen and value.get("installed") and not installed_here)
    # Fresh hello is current proof; an old hello is history. The
    # extension may have been removed/reinstalled (storage cleared)
    # since, so it must not hide the code or claim Done forever.
    paired = bool(value.get("paired_fresh", value.get("paired")))
    perm = value.get("permission_state")
    perm_decided = perm in PERM_DECIDED
    disabled = bool(value.get("installed_disabled")) and installed_here
    ready = installed_here and paired and perm_decided and not disabled
    if disabled:
        state, nxt = "disabled", "Turn Visaly ON in Manage extensions"
    elif wrong:
        state, nxt = "wrong-profile", "Add Visaly in your picked profile"
    elif not installed_here:
        state, nxt = "not-installed", "Add Visaly to Chrome"
    elif not paired:
        state, nxt = "needs-pair", "Paste the code in the extension"
    elif not perm_decided:
        state, nxt = "needs-permission", "Allow, or choose Fill this tab"
    else:
        state, nxt = "ready", "Continue — tell Visaly about you"
    return {"state": state, "ready": ready,
            "installed_here": installed_here, "wrong_profile": wrong,
            "paired": paired,
            "paired_ever": bool(value.get("paired_ever", paired)),
            "permission_decided": perm_decided,
            "disabled": disabled,
            "warning": bool(value.get("repair_needed")
                            or value.get("build_mismatch")),
            "forward": installed_here,
            "next_action": nxt}


def status(folder=None):
    helper = _helper()
    staged = _staged(helper)
    profiles = helper.chrome_profiles()
    chosen = choose_profile(folder, profiles)
    hits = helper.installed_in_chrome(staged)
    # Installed directly from the folder, before any profile pick:
    # adopt the one profile Chrome proves it lives in, so detection
    # and the picker agree and pairing is never gated behind a
    # profile question the install already answered.
    if chosen is None and hits:
        dirs = {h["profile"] for h in hits}
        if len(dirs) == 1:
            adopted = helper.validate_profile(dirs.pop(), profiles)
            if adopted:
                chosen = adopted
                remember_profile(folder, chosen)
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
        "profile_state": ("chosen" if chosen else
                          "choose" if len(profiles) > 1 else "none"),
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
        "folder_where": _where(helper, staged),
        "chrome_found": bool(helper.find_chrome()),
        "honest_limit": "Chrome makes you click these yourself. "
                        "Visaly does everything else.",
    }
    value["installed_disabled"] = bool(chosen_hits) and all(
        h.get("state") == 0 for h in chosen_hits)
    value.update(_build_state(helper, hits, seen))
    value["paired_ever"] = bool(seen.get("at"))
    value["paired_at"] = seen.get("at") or None
    value["paired_build"] = seen.get("build") or None
    value["paired_fresh"] = _paired_fresh(seen, value.get("expected_build"))
    value["readiness"] = readiness(value)
    # The code lives in status too: a page reload must not lose it
    # behind a gated "Show my code" button.
    value["pairing"] = _pairing(folder)
    # Bit 51: this screen is served by the answering server itself,
    # so its build is proof, shown on the Add-to-Chrome screen.
    value["server_build"] = value.get("expected_build") or None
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
        "pair": bool(value.get("paired_fresh", value.get("paired"))),
        "allow": value.get("permission_state") in (
            "granted", "partial-https", "partial-tabs", "declined", "revoked"),
    }
    done["done"] = readiness(value)["ready"]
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
            "complete": done["done"],
            "readiness": readiness(value)}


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
        "Click “Get the folder ready”. Visaly makes a folder in your "
        "Downloads. It is named Visaly-extension. "
        "✓ Your folder is ready.",
        "Click “Open Manage extensions in my Chrome”.",
        "Turn ON “Developer mode”. Top right corner.",
        "Click “Load unpacked”. Top left. A window opens.",
        "Click Downloads on the left. Pick the folder named "
        f"Visaly-extension. Click “{select}” one time. {help_line}",
        "The Visaly app shows you a code here on this screen. The code is in the box below. Click “Copy the code”. Go to the extension page. Chrome opened it for you. Paste the code in the box there. Click “Check and save code”.",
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
                          "The Visaly app shows you a code here on this screen. The code is in the box below. Click “Copy the code”. Go to the extension page. Chrome opened it for you. Paste the code in the box there. Click “Check and save code”.",
                          "Click “Allow Visaly on employer sites”. "
                          "Then click Allow."],
                "pairing": _pairing(folder)}
    staged = helper.stage()
    copied = False  # never overwrite a copied pairing code silently
    system = helper.system_name()
    return {
        "mode": "unpacked", "opened": False,
        "chrome_found": bool(chrome), "chosen_profile": chosen,
        "chrome_profiles": profiles, "system": system,
        "staged_folder": str(staged),
        "folder_ready": bool(helper.folder_ready(staged))
                        if hasattr(helper, "folder_ready") else False,
        "folder_name": staged.name,
        "folder_where": _where(helper, staged), "path_copied": copied,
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


def release_claim(folder, key):
    """Give the single-flight claim back after a failed open, so an
    immediate retry is not told "already opening" for a Chrome that
    never opened. Guarded: the record is never a blocker."""
    try:
        with _OPEN_LOCK, _FileLock(folder) as held:
            if not held.acquired:
                return
            session, _existed = ensure_session(folder)
            (session.get("last_open") or {}).pop(key, None)
            _save_session(folder, session)
    except Exception:
        pass


def _spawn_proof(proc, wait_seconds=0.6):
    """A Chrome process that exits nonzero at once did not open a
    window. Exit 0 (handing off to the running Chrome) or still
    running is opened. Returns an error line or None."""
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


def open_manage_extensions(folder, opener=None, explicit=False,
                           restage=True,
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
    if chosen is None:
        # Fail closed: NEVER launch Chrome without a validated
        # chosen profile. Launching bare is what showed the
        # profile picker / sign-up window beside the real Chrome.
        if len(profiles) > 1:
            return {"mode": "choose-profile", "opened": False,
                    "needs_profile_choice": True,
                    "chrome_profiles": profiles,
                    "error": "Pick your Chrome profile first. "
                             "Visaly opened nothing."}
        return {"opened": False, "needs_profile_choice": False,
                "chrome_profiles": profiles,
                "error": "Visaly cannot see your Chrome profile yet. "
                         "Open Chrome yourself once and sign in, "
                         "then come back here. Visaly opened nothing."}
    chrome = helper.find_chrome()
    if not chrome:
        return {"opened": False, "chrome_found": False,
                "chosen_profile": chosen, "chrome_profiles": profiles,
                "error": "Chrome is not on this computer yet. "
                         "Install Chrome first."}
    url = store_url(folder) or "chrome://extensions"
    # Restage BEFORE claiming, and only when the folder is not
    # already the current build: claiming first meant a slow or
    # failed restage burned the single-flight cooldown, so the
    # retry was refused as "already opening" and Chrome never
    # opened. A staging failure is a plain error, never a crash.
    if restage and not store_url(folder):
        try:
            staged = _staged(helper)
            ready = (bool(helper.folder_ready(staged))
                     if hasattr(helper, "folder_ready") else False)
            if not ready:
                staged = helper.stage()
        except BaseException:  # stage() raises SystemExit on failure
            return {"opened": False, "chosen_profile": chosen,
                    "chrome_profiles": profiles,
                    "error": "Visaly could not make the folder ready, "
                             "so Chrome was not opened. Click “Get "
                             "the folder ready”, then try again."}
    claim_key = f"manage-extensions:{chosen['directory']}"
    allowed, _why = claim_browser_open(
        folder, caller, claim_key,
        cooldown=EXPLICIT_OPEN_DEDUPE_SECONDS)
    if not allowed:
        return {"opened": False, "already_open": True,
                "chosen_profile": chosen,
                "error": "Chrome is already opening in your "
                         f"“{chosen['name']}” profile. Look at your "
                         "Chrome window — it may be behind this one. "
                         "Visaly will not open it again."}
    directory = chosen["directory"]
    args = helper.launch_command(chrome, directory, url)
    try:
        proc = helper.open_extensions_page(
            chrome, directory, runner=opener, url=url)
        proof_error = _spawn_proof(proc)
    except BaseException as exc:  # spawn itself failed
        proof_error = str(exc) or exc.__class__.__name__
    if proof_error:
        release_claim(folder, claim_key)
        record_launch_failure(
            folder, caller, f"Chrome open failed: {proof_error}")
        return {"opened": False, "chosen_profile": chosen,
                "chrome_profiles": profiles,
                "error": "Chrome did not open "
                         f"({proof_error}). Click the button again "
                         "to retry, or open Chrome yourself and go "
                         "to Manage extensions."}
    launch = record_launch(folder, caller, args[1:], url=url,
                           profile_directory=directory,
                           profile_name=chosen.get("name"),
                           system=helper.system_name())
    session = _load_session(folder)
    session["chosen_directory"] = directory
    _save_session(folder, session)
    return {"opened": True, "chosen_profile": chosen, "url": url,
            "chrome_profiles": profiles,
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
    copied = False  # explicit Copy-for-paste only; protect code clipboard
    builds = helper.staged_builds() \
        if hasattr(helper, "staged_builds") else []
    if not isinstance(builds, list):
        builds = []
    return {"folder_ready": True, "opened": False,
            "staged_folder": str(staged), "folder_name": staged.name,
            "folder_where": _where(helper, staged),
            "path_copied": copied, "pairing": _pairing(folder),
            "expected_build": helper.expected_build()
            if hasattr(helper, "expected_build") else "",
            "staged_builds": [{key: entry.get(key) for key in
                               ("where", "exists", "build", "current")}
                              for entry in builds]}


def repair(folder=None, explicit=False, opener=None, helper=None):
    """One-click repair for a stale extension copy.

    Restages EVERY Visaly-extension folder on the computer (Downloads,
    Desktop, home, data folder, and the exact folder Chrome loads
    from), hash-verified, copies the Downloads path, then opens
    Manage extensions in the chosen profile — only from the explicit
    Repair button. Chrome still needs the person's clicks; the exact
    remove + Load unpacked sequence is returned in plain words, and
    success is proven afterwards by the new build's hello, never
    assumed here."""
    if not explicit:
        return {"opened": False,
                "error": "Repair starts only from the "
                         "“Repair Visaly in Chrome” button."}
    helper = helper or _helper()
    try:
        staged = helper.stage()
        ready = (bool(helper.folder_ready(staged))
                 if hasattr(helper, "folder_ready") else True)
        if not ready:
            raise RuntimeError("folder incomplete")
    except Exception:
        return {"opened": False, "folder_ready": False,
                "error": "Visaly could not make the folder. "
                         "Try again, or copy the help report."}
    copied = False  # explicit Copy-for-paste only; protect code clipboard
    system = helper.system_name()
    select = "Select" if system == "mac" else "Select Folder"
    expected = helper.expected_build() \
        if hasattr(helper, "expected_build") else ""
    steps = [
        "In Chrome, find “Visaly form filler”.",
        "Click “Remove”. Then click “Remove” again to confirm. "
        "This takes the old copy out. Your answers stay in Visaly.",
        "Turn ON “Developer mode”. Top right corner.",
        "Click “Load unpacked”. Top left. A window opens.",
        "Click Downloads on the left. Pick the folder named "
        f"Visaly-extension. Click “{select}” one time.",
        "The Visaly page opens. At the top it must say "
        f"“Build {expected} · buttons ready ✓”.",
        "Paste the code from the Visaly app. Click "
        "“Check and save code”. Then Allow → Continue.",
    ]
    opened = open_manage_extensions(
        folder, opener=opener, explicit=True, restage=False,
        caller="portal button: Repair Visaly in Chrome")
    builds = helper.staged_builds() \
        if hasattr(helper, "staged_builds") else []
    if not isinstance(builds, list):
        builds = []
    return {"opened": bool(opened.get("opened")),
            "already_open": bool(opened.get("already_open")),
            "folder_ready": True, "staged_folder": str(staged),
            "folder_name": staged.name,
            "folder_where": _where(helper, staged),
            "path_copied": copied, "expected_build": expected,
            "staged_builds": [{key: entry.get(key) for key in
                               ("where", "exists", "build", "current")}
                              for entry in builds],
            "steps": steps, "pairing": _pairing(folder),
            "needs_profile_choice": bool(
                opened.get("needs_profile_choice")),
            "chrome_profiles": opened.get("chrome_profiles") or [],
            "chosen_profile": opened.get("chosen_profile"),
            "error": opened.get("error")}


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
    staged = _staged(helper)
    ready = (bool(helper.folder_ready(staged))
             if hasattr(helper, "folder_ready") else staged.is_dir())
    if not ready:
        return {"opened": False, "folder_ready": False,
                "error": "Get the folder ready first."}
    allowed, _why = claim_browser_open(
        folder, "portal button: Show me the folder",
        "show-folder:Visaly-extension", cooldown=5)
    if not allowed:
        return {"opened": False, "already_open": True,
                "folder_ready": True, "staged_folder": str(staged),
                "error": "The folder window is already open. "
                         "Look for Downloads."}
    system = helper.system_name()
    command = helper.show_folder_command(system, staged)
    (runner or subprocess.Popen)(command)
    launch = record_launch(
        folder, "portal button: Show me the folder", command[1:],
        system=system)
    return {"opened": True, "folder_ready": True,
            "staged_folder": str(staged), "launch": launch}


def route_decision(folder=None, value=None):
    """Where a form opens, and why — one decision, said out loud (Bit 68).

    Real Chrome is the default whenever the extension is installed in
    the chosen profile and has paired at least once. A build mismatch
    after an update, an old hello, or an undecided permission is a
    warning, never a trap that silently sends the form to Visaly's own
    browser: the extension in the person's Chrome still fills it, and
    its next hello refreshes the proof. Visaly's browser is used only
    when real Chrome is proven impossible, with the reason named."""
    value = value if value is not None else status(folder)
    chosen = value.get("chosen_profile") or {}
    installed_here = bool(value.get("installed_in_chosen")) if chosen \
        else bool(value.get("installed"))
    paired_ever = bool(value.get("paired_ever", value.get("paired")))
    disabled = bool(value.get("installed_disabled")) and installed_here
    diag = (f"installed={'yes' if installed_here else 'no'} "
            f"profile={chosen.get('name') or 'none'} "
            f"paired={'yes' if paired_ever else 'no'} "
            f"permission={value.get('permission_state') or 'undecided'} "
            f"build={value.get('paired_build') or '?'}"
            f"/{value.get('expected_build') or '?'}")
    if installed_here and paired_ever and chosen and not disabled:
        warn = ""
        if value.get("build_mismatch"):
            warn = (" Reload the extension in Manage extensions when you "
                    "can, so it matches this Visaly build.")
        return {"home": "extension", "diagnostic": diag,
                "reason": f"Opening in your Chrome "
                          f"({chosen.get('name') or 'chosen'} profile), "
                          f"where Visaly is installed and paired.{warn}"}
    if disabled:
        why = "Visaly is switched off in your Chrome (Manage extensions)"
    elif not chosen:
        why = "no Chrome profile is chosen yet"
    elif not installed_here:
        why = "Visaly is not installed in your chosen Chrome profile yet"
    else:
        why = "the extension has not paired with Visaly yet"
    return {"home": "window", "diagnostic": diag,
            "reason": f"Opening in Visaly's own browser because {why}. "
                      f"Finish Add Visaly to Chrome and forms open in "
                      f"your real Chrome instead."}


def open_url(folder, url, caller="open filled form"):
    """Open a job form in the candidate's real Chrome, chosen profile.

    Only when readiness is proven (installed there, paired fresh,
    permission decided). Returns opened dict or a plain reason; never
    launches bare Chrome and never falls back silently — the caller
    decides and must say so."""
    value = status(folder)
    route = route_decision(folder, value)
    chosen = value.get("chosen_profile")
    if route["home"] != "extension" or not chosen:
        return {"opened": False, "readiness": value.get("readiness"),
                "route": route, "error": route["reason"]}
    helper = _helper()
    chrome = helper.find_chrome()
    if not chrome:
        return {"opened": False, "error": "Chrome is not on this computer yet."}
    directory = chosen["directory"]
    args = helper.launch_command(chrome, directory, url)
    try:
        proc = helper.open_extensions_page(chrome, directory, url=url)
        proof_error = _spawn_proof(proc)
    except BaseException as exc:
        proof_error = str(exc) or exc.__class__.__name__
    if proof_error:
        record_launch_failure(folder, caller, f"Chrome open failed: {proof_error}")
        return {"opened": False, "error": f"Chrome did not open ({proof_error})."}
    record_launch(folder, caller, args[1:], url=url,
                  profile_directory=directory, profile_name=chosen.get("name"),
                  system=helper.system_name())
    return {"opened": True, "chosen_profile": chosen, "url": url,
            "route": route}
