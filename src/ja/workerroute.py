"""Browser-worker routing and pacing (Bit 19): helper first, never hammer a host.

The in-page helper runs in the candidate's own browser, with their real
session; the automatic walker drives a separate browser and is far more
likely to trip a site's behaviour checks. So the helper is the default
route whenever the candidate's browser is around, the walker is a
recorded fallback, and a host that has blocked the walker before is
helper-only from then on. Explicit blocks and robot checks are always
respected and parked for the candidate -- this module reduces
false-positive blocks, it never evades a check: no fingerprint spoofing,
no CAPTCHA solving, no retrying through a block.

Pacing is per host and clock-injectable for tests: one form at a time
per host, a minimum spacing between starts on the same host, and
exponential backoff after a warning or block. State is host names and
timestamps only, in the candidate's own folder.
"""

import json
import logging
import os
import secrets
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from . import desktop
from urllib.parse import urlsplit

from . import policy

log = logging.getLogger(__name__)

DEFAULT_MIN_SPACING = 90          # seconds between starts on one host
MAX_SPACING = 3600
IN_FLIGHT_STALE = 30 * 60         # a crashed run frees its host after this
HELPER_FRESH = 10 * 60            # helper seen this recently = browser around
ROUTES = ("helper-first", "helper-only", "walker")
ROBOT_CHECK_KEEP = 14 * 86400   # as web/tabs.py remembers a refusal
WALKER_BLOCK_KEEP = 90 * 86400  # hard-block memory eases after a quarter


def host_of(url):
    try:
        return (urlsplit(str(url or "")).hostname or "").lower()
    except ValueError:
        return ""


def settings(folder):
    """Candidate overrides from policy.json `worker`, clamped to sane ranges."""
    raw = {}
    if folder:
        try:
            raw = policy.load(Path(folder)).get("worker") or {}
        except Exception:  # noqa: BLE001 - a bad policy must not break routing
            raw = {}
    route = raw.get("route") if raw.get("route") in ROUTES else "helper-first"
    try:
        spacing = int(raw.get("min_spacing_seconds", DEFAULT_MIN_SPACING))
    except (TypeError, ValueError):
        spacing = DEFAULT_MIN_SPACING
    return {"route": route,
            "min_spacing_seconds": max(0, min(MAX_SPACING, spacing)),
            "locale": str(raw.get("locale") or ""),
            "timezone": str(raw.get("timezone") or "")}


def helper_available(folder, now=None):
    """The candidate's browser has checked in recently (helper heartbeat file)."""
    if not folder:
        return False
    seen = Path(folder) / "chrome-helper.seen"
    try:
        return (now or time.time()) - seen.stat().st_mtime <= HELPER_FRESH
    except OSError:
        return False


def walker_blocked(folder, url, now=None):
    """This host turned the walker away before: structure trait or the
    robot-check memory. Either way it is helper-only now.

    M8: hosts match exactly (or as a true subdomain), never by
    substring — "example.com" in "example.com.evil.example" or
    "evil-example.com" is a different site — and every memory expires:
    robot checks after two weeks, a walker block after a quarter."""
    host = host_of(url)
    if not folder or not host:
        return False
    now = time.time() if now is None else now
    entry = _load(folder).get(host) or {}
    if entry.get("walker_blocked"):
        # the pacing mark carries the expiry; the structure trait is its
        # mirror and must not outlive it (M8)
        until = entry.get("walker_blocked_until") or entry.get("blocked_until")
        return bool(until and now < float(until))
    try:
        from . import structure

        from datetime import datetime, timezone  # noqa: PLC0415
        if structure.has_trait(Path(folder), host, "walker_blocked",
                               now=datetime.fromtimestamp(now, timezone.utc)):
            return True
    except Exception as error:  # noqa: BLE001 - no trait store, fall through
        log.warning("trait store unreadable for %s: %s", host, error)
    try:
        known = json.loads((Path(folder) / "robot-checks.json").read_text("utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(known, dict):
        return False
    from datetime import date, datetime, timezone  # noqa: PLC0415

    path_parts = [p.lower() for p in urlsplit(str(url or "")).path.split("/")
                  if p]
    for key, seen in known.items():
        try:
            when = datetime.combine(date.fromisoformat(str(seen)[:10]),
                                    datetime.min.time(),
                                    tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
        if now - when > ROBOT_CHECK_KEEP or when > now + 86400:
            continue  # expired (or a clock-skewed future mark)
        key = str(key).lower()
        if ":" in key:  # "vendor:slug": slug is an exact path part and
            vendor, slug = key.split(":", 1)  # vendor an exact host label
            labels = {"ashby": {"ashby", "ashbyhq"},
                      "greenhouse": {"greenhouse"},
                      "lever": {"lever"},
                      "workday": {"workday", "myworkdayjobs", "myworkdaysite"},
                      }.get(vendor, {vendor})
            if slug and slug in path_parts \
                    and labels & set(host.split(".")):
                return True
        elif host == key or host.endswith("." + key):
            return True
    return False


def decide(folder, url, *, helper=None, now=None):
    """{route: helper|walker|parked, reason: plain words, host}.

    A candidate override can choose helper-only or walker, but no
    override sends the walker back to a host that blocked it."""
    host = host_of(url)
    choice = settings(folder)["route"]
    if folder:
        from . import blocks

        remembered = blocks.strategy_for(folder, url, now)
        if remembered["strategy"] == "park":
            return {"route": "parked", "host": host,
                    "reason": remembered["plain"]}
        if remembered["strategy"] == "helper-only":
            return {"route": "parked", "host": host,
                    "reason": remembered["plain"]}
    if walker_blocked(folder, url, now):
        return {"route": "parked", "host": host,
                "reason": "This site turned Visaly's automatic browser away before, "
                          "so this form is for your own browser, where Visaly fills "
                          "it in with you."}
    if choice == "helper-only":
        return {"route": "helper", "host": host,
                "reason": "You set Visaly to fill forms only in your own browser."}
    if choice == "walker":
        return {"route": "walker", "host": host,
                "reason": "You set Visaly to use its automatic browser."}
    available = helper_available(folder, now) if helper is None else helper
    if available:
        return {"route": "helper", "host": host,
                "reason": "Your browser is here, so Visaly fills this form in it — "
                          "sites trust your own session most."}
    return {"route": "walker", "host": host,
            "reason": "Your browser has not checked in recently, so Visaly's "
                      "automatic browser takes this one, paced for the site."}


# --- pacing state -------------------------------------------------------------

def _state_path(folder):
    return Path(folder) / "worker-pacing.json"


def _load(folder):
    try:
        data = json.loads(_state_path(folder).read_text("utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


_LOCK = threading.Lock()


@contextmanager
def _locked(folder):
    """One pacing read-modify-write at a time, across threads and
    processes: concurrent claims used to read the same state, both
    claim the host, and the second save lost the first."""
    with _LOCK:
        handle = None
        try:
            path = Path(folder) / ".worker-pacing.lock"
            path.parent.mkdir(parents=True, exist_ok=True)
            handle = open(path, "a+")  # noqa: SIM115
            deadline = time.time() + 10
            while True:
                try:
                    if os.name == "nt":
                        import msvcrt  # noqa: PLC0415

                        handle.seek(0)
                        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl  # noqa: PLC0415

                        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if time.time() >= deadline:
                        break  # proceed: pacing must not deadlock a fill
                    time.sleep(0.02)
            yield
        finally:
            if handle is not None:
                handle.close()


def _save(folder, data):
    path = _state_path(folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(
        f".{path.name}.{os.getpid()}.{secrets.token_hex(6)}.tmp")
    try:
        fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(json.dumps(data, indent=1, sort_keys=True) + "\n")
        desktop.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def due_in(folder, url, now=None):
    """Seconds until this host may start another form (0 = now)."""
    host = host_of(url)
    if not folder or not host:
        return 0
    now = time.time() if now is None else now
    entry = _load(folder).get(host) or {}
    waits = [0.0]
    if folder:
        from . import blocks

        waits.append(blocks.strategy_for(folder, url, now)["wait_seconds"])
    if entry.get("blocked_until"):
        waits.append(entry["blocked_until"] - now)
    if entry.get("last_started"):
        waits.append(entry["last_started"]
                     + settings(folder)["min_spacing_seconds"] - now)
    if entry.get("in_flight") and now - entry["in_flight"] < IN_FLIGHT_STALE:
        waits.append(IN_FLIGHT_STALE - (now - entry["in_flight"]))
    return max(0, int(max(waits) + 0.999)) if max(waits) > 0 else 0


def claim(folder, url, now=None):
    """Take the host's one slot. Returns wait seconds (0 = claimed).
    The due check and the claim are one locked step, so exactly one
    concurrent caller wins the host."""
    if not folder:
        return 0
    host = host_of(url)
    if not host:
        return 0
    now = time.time() if now is None else now
    with _locked(folder):
        wait = due_in(folder, url, now)
        if wait:
            return wait
        data = _load(folder)
        entry = data.setdefault(host, {})
        entry["last_started"] = now
        entry["in_flight"] = now
        entry["starts"] = int(entry.get("starts") or 0) + 1
        _save(folder, data)
        return 0


def release(folder, url, now=None):
    if not folder:
        return
    host = host_of(url)
    with _locked(folder):
        data = _load(folder)
        if host in data:
            data[host].pop("in_flight", None)
            data[host]["last_finished"] = time.time() if now is None else now
            _save(folder, data)


def note_warning(folder, url, *, blocked=False, kind="", headers=None,
                 retry_after=None, now=None):
    """A warning or explicit block: back off exponentially, remember a
    block as a structure trait so the host becomes helper-only."""
    if not folder:
        return None
    host = host_of(url)
    if not host:
        return None
    now = time.time() if now is None else now
    with _locked(folder):
        data = _load(folder)
        entry = data.setdefault(host, {})
        entry["warnings"] = int(entry.get("warnings") or 0) + 1
        base = 15 * 60 if blocked else 5 * 60
        delay = min(24 * 3600, base * 2 ** (entry["warnings"] - 1))
        entry["blocked_until"] = now + delay
        if blocked:
            entry["walker_blocked"] = True
            entry["walker_blocked_until"] = now + WALKER_BLOCK_KEEP
        entry.pop("in_flight", None)
        _save(folder, data)
    if blocked:
        try:
            from . import structure

            structure.note_trait(Path(folder), host, "walker_blocked")
        except Exception as error:  # noqa: BLE001 - pacing memory still holds
            log.warning("walker-blocked trait not noted for %s: %s",
                        host, error)
    if kind:
        from . import blocks

        noted = blocks.note_block(folder, url, kind, headers=headers,
                                  retry_after=retry_after, now=now)
        delay = max(delay, noted["wait_seconds"])
    return delay


def order_ready(folder, items, now=None):
    """Queue fairness: due hosts first, then the host idle longest, so one
    busy portal never starves the rest and no host is hammered. `items`
    are dicts with a `url`; original order breaks ties."""
    now = time.time() if now is None else now
    state = _load(folder) if folder else {}

    def key(pair):
        index, item = pair
        host = host_of(item.get("url"))
        wait = due_in(folder, item.get("url"), now) if folder else 0
        last = (state.get(host) or {}).get("last_started") or 0
        return (wait > 0, wait, last, index)

    return [item for _, item in sorted(enumerate(items), key=key)]


def summary(folder, now=None):
    """Plain-words routing/pacing state for the dashboard. Hosts and waits
    only; nothing about answers or applications."""
    if not folder:
        return {"route": "helper-first", "waiting": [], "blocks": []}
    now = time.time() if now is None else now
    waiting = []
    for host, entry in sorted(_load(folder).items()):
        wait = due_in(folder, f"https://{host}/", now)
        if wait:
            waiting.append({"host": host, "wait_seconds": wait,
                            "warnings": int(entry.get("warnings") or 0)})
    from . import blocks

    return {"route": settings(folder)["route"],
            "helper_here": helper_available(folder, now),
            "min_spacing_seconds": settings(folder)["min_spacing_seconds"],
            "waiting": waiting, "blocks": blocks.summary(folder, now)}


def profile_options(folder):
    """Locale/timezone for the walker's persistent profile, from the
    candidate's own settings and profile -- consistent every run, never
    spoofed, never cleared between applications on a portal."""
    chosen = settings(folder)
    locale, zone = chosen["locale"], chosen["timezone"]
    if folder and not zone:
        try:
            adjacent = json.loads((Path(folder) / "adjacent.json").read_text("utf-8"))
            zone = str(adjacent.get("timezone") or "")
        except (OSError, ValueError):
            pass
    if folder and not locale:
        try:
            from . import db

            with db.reading(Path(folder)) as connection:
                row = connection.execute(
                    "SELECT profile_json FROM profile_revisions"
                    " ORDER BY rowid DESC LIMIT 1").fetchone()
            profile = json.loads(row["profile_json"]) if row else {}
            locale = str(profile.get("local_locale")
                         or profile.get("english_locale") or "")
        except Exception as error:  # noqa: BLE001 - defaults below are honest
            log.warning("profile locale unreadable, using defaults: %s",
                        error)
    options = {}
    if locale:
        options["locale"] = locale
    if zone and zone != "UTC":
        options["timezone_id"] = zone
    return options
