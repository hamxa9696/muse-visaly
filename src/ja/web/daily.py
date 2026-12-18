"""The daily job search: `python -m ja.web.daily`.

Once every 24 hours (and when the candidate presses Find jobs) Visaly refreshes the official
sponsor lists, reads the employer job boards and the open job APIs again, and checks the
mailbox for employer replies when one is connected. No model is used: postings are stored with
their visa evidence, and the Jobs page tags them from their titles.
"""

import json
import sys
from datetime import UTC, datetime, timedelta

from .. import hosts, policy, run
from . import sources, state

EVERY = timedelta(hours=24)


def _stamp(value):
    """A stored policy stamp as an aware datetime, or None when corrupt:
    a hand-mangled stamp reads as "never run", never a crash. Naive
    stamps are read as UTC (that is how they are written)."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        moment = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _section(data, *keys):
    for key in keys:
        data = data.get(key) if isinstance(data, dict) else None
    return data if isinstance(data, dict) else {}


def settings(folder=None):
    """{'on': bool, 'last': ISO time or None, 'next': ISO time or None}; on by default."""
    data = _section(policy.load(folder or state.folder()),
                    "dashboard", "daily_search")
    moment = _stamp(data.get("last"))
    last = moment.isoformat(timespec="seconds") if moment else None
    on = data.get("on", True) is not False
    upcoming = (moment + EVERY).isoformat(timespec="seconds") if moment else None
    return {"on": on, "last": last, "next": upcoming if on else None}


def save(**changes):
    folder = state.folder()
    data = policy.load(folder)
    if not isinstance(data.get("dashboard"), dict):
        data["dashboard"] = {}
    if not isinstance(data["dashboard"].get("daily_search"), dict):
        data["dashboard"]["daily_search"] = {}
    data["dashboard"]["daily_search"].update(changes)
    policy.save(folder, data)
    return settings(folder)


def wait_until(now=None):
    """When the next search may start (24 hours after the last one started), or None when it
    may start now. Pressing Find jobs follows the same rule as the schedule."""
    moment = _stamp(settings()["last"])
    if not moment:
        return None
    now = now if isinstance(now, datetime) else datetime.now(UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    if moment > now + timedelta(hours=1):
        return None  # a future stamp is corrupt, not a 24h+ lockout
    upcoming = moment + EVERY
    return upcoming.isoformat(timespec="seconds") if now < upcoming else None


def due(now=None):
    current = settings()
    if not current["on"]:
        return False
    now = now if isinstance(now, datetime) else datetime.now(UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    moment = _stamp(current["last"])
    if not moment or moment > now + timedelta(hours=1):
        return True
    return now - moment >= EVERY


def main():
    folder = state.folder()
    chosen = policy.load(folder)
    summary = {}
    # sponsor lists, employer replies in the mailbox (rules only), employer job boards
    finding = dict(chosen.get("discovery", {}))
    finding.setdefault("countries", state.search_countries(folder))  # the candidate's goals
    run.search(folder, summary, finding, finding.get("seeds"), chosen, None, hosts.invoke)
    ready = [name for name, source in sources.SOURCES.items() if name != "boards" and (
        not source["key"] or sources.keychain("visaly-adzuna", "app_id"))]
    summary["sources"] = sources.search(state.db, "", ready)
    found = sum(board.get("new", 0) for board in summary.get("discovered", []))
    found += sum(s.get("new", 0) for s in summary["sources"].values())
    print(json.dumps({"ok": True, "new": found,
                      "boards": len(summary.get("discovered", [])),
                      "sources": summary["sources"]}, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
