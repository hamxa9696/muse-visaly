"""Block taxonomy, per-host memory, official-route preference (Bit 20).

Sites turn a browser away in different ways, and the right answer differs:
a firewall or robot check is respected and parked for the candidate, a
rate limit asks for longer spacing, an empty form or redirect loop may
mean the employer's own ATS page is the better route. This module names
each shape, remembers it per host (host, kind, counts and timestamps
only -- never page text, answers or credentials), and picks the next
strategy so Visaly never retries the same way immediately and never
evades an explicit check: no fingerprint spoofing, no CAPTCHA solving,
no proxy or identity rotation. Memory decays after success and time so
a site that recovers is not punished forever; a hard block of the
automatic walker stays helper-only (Bit 19) until the candidate's own
browser succeeds there repeatedly.

Official-route preference: when a job board blocks or stalls, the same
job on the employer's own ATS is usually the calmer route. A switch is
offered only when the link is a known ATS and the employer and job
title both match the posting; the candidate is told plainly.
"""

import json
import os
import secrets
import re
import time
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import unquote, urlsplit

from . import desktop

# kind -> (hard?, strategy, base spacing seconds, plain words)
KINDS = {
    "firewall": (True, "helper-only", 3600,
                 "This site's security turned Visaly's browser away. "
                 "Visaly does not try to get past a block: open the job in "
                 "your own browser and Visaly fills it in with you there."),
    "robot_check": (True, "park", 3600,
                    "This site is showing a robot check. Complete it yourself "
                    "in your own browser; Visaly never does this and waits "
                    "for you."),
    "account_restricted": (True, "park", 86400,
                           "This site has restricted your account. Visaly has "
                           "stopped here so it does not make things worse; "
                           "sort the account out with the site yourself."),
    "geo": (True, "park", 86400,
            "This site will not show the job from your country. Visaly has "
            "left it as it is."),
    "rate_limit": (False, "longer-spacing", 900,
                   "This site asked Visaly to slow down. Visaly is waiting "
                   "longer between visits to it instead of pushing."),
    "slow_down": (False, "longer-spacing", 900,
                  "This site asked for an extra check or a slower pace. "
                  "Visaly is spacing its visits out and will use your own "
                  "browser here if it happens again."),
    "empty_form": (False, "official-route", 900,
                   "This page opened without a form on it. Visaly will look "
                   "for the employer's own application page instead of "
                   "reloading this one."),
    "redirect_loop": (False, "official-route", 900,
                      "This page kept sending Visaly round in circles. "
                      "Visaly will look for the employer's own application "
                      "page instead of following the loop."),
    "login_loop": (False, "park", 1800,
                   "This site kept asking you to sign in again. Sign in "
                   "yourself in your own browser; Visaly resumes once the "
                   "form opens."),
}

_PATTERNS = (
    ("account_restricted",
     r"account (has been |is )?(restricted|suspended|disabled|locked|"
     r"temporarily (restricted|suspended|locked))|your account (is|has been) "
     r"(restricted|suspended)|unusual activity.*account|account.*under review"),
    ("firewall",
     r"access (is )?(temporarily )?(restricted|denied|blocked)|you have been "
     r"blocked|request (was )?blocked|(triggered|tripped) a security "
     r"(action|rule|solution|check)|security service to protect itself|"
     r"your ip( address)? (has been |was )?blocked|\bblocked by (the )?"
     r"(website|site|firewall|security)|403 forbidden|error 1020|"
     r"attention required.*cloudflare|this request was blocked"),
    ("robot_check",
     r"verify (that )?you are (a )?human|are you a robot|i'?m not a robot|"
     r"checking your browser|just a moment|press (and|&) hold|"
     r"bot detection|captcha|verification required|complete the "
     r"(security )?check to continue"),
    ("geo",
     r"not available in your (country|region)|content (is )?not available "
     r"in your location|access from your country is (blocked|restricted)|"
     r"not available in your location"),
    ("rate_limit",
     r"too many requests|rate limit|slow down.*too (many|fast)|"
     r"429|please wait .* before (trying|applying) again|"
     r"you are (doing|going) (that|this) too (often|fast)"),
    ("slow_down",
     r"unusual (traffic|activity) from your (network|computer|device)|"
     r"additional verification (is )?required|verify your identity to "
     r"continue|we (noticed|saw) (unusual|suspicious)|"
     r"please (slow down|wait a (moment|minute))|pardon our interruption"),
    ("login_loop",
     r"session (has )?expired.*(sign|log) in|please (sign|log) in again|"
     r"you (have been|were) (signed|logged) out"),
)

MAX_DELAY = 7 * 86400
DECAY_AFTER = 30 * 86400      # soft memory forgotten after a quiet month
HARD_DECAY_AFTER = 90 * 86400  # spacing for hard blocks eases after a quarter


def retry_after_seconds(headers, now=None):
    """Retry-After as seconds (delta or HTTP date), or None."""
    if not headers:
        return None
    value = None
    items = headers.items() if hasattr(headers, "items") else headers
    for key, val in items:
        if str(key).lower() == "retry-after":
            value = str(val).strip()
            break
    if not value:
        return None
    if value.isdigit():
        return max(0, min(MAX_DELAY, int(value)))
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when is None:
        return None
    now = time.time() if now is None else now
    return max(0, min(MAX_DELAY, int(when.timestamp() - now)))


def classify(text="", *, status=None, headers=None, redirects=(),
             field_count=None, login_repeats=0, now=None):
    """Name the block a page/response shows, or '' when the way is open.

    Signals only: page words, HTTP status/headers, the redirect chain,
    how many fields the form actually showed, how often sign-in bounced.
    A real form on the page (field_count > 2) means wording alone is not
    a block -- a banner about security beside a working form must not
    park a live application."""
    words = re.sub(r"\s+", " ", str(text or "")).lower()
    if status == 429:
        return "rate_limit"
    if status == 403 and field_count is not None and field_count <= 2:
        return "firewall"
    chain = [str(u or "") for u in redirects]
    if len(chain) >= 4 and len(set(chain)) <= 2:
        return "redirect_loop"
    if login_repeats >= 3:
        return "login_loop"
    # H9: CAPTCHA / robot-check wording is a block however many fields
    # the page also shows; a form beside a robot check is still gated
    # by it, and Visaly never works through one.
    robot = dict(_PATTERNS)["robot_check"]
    if re.search(robot, words):
        return "robot_check"
    form_showing = field_count is not None and field_count > 2
    if not form_showing:
        for kind, pattern in _PATTERNS:
            if re.search(pattern, words):
                if kind == "login_loop" and login_repeats < 2:
                    continue
                return kind
        if field_count == 0 and words and not re.search(
                r"apply|application|sign in|log in", words):
            return "empty_form"
    return ""


def plain(kind):
    return KINDS.get(kind, (False, "park", 900,
                            "This site stopped Visaly. It has been left "
                            "for you rather than retried the same way."))[3]


def strategy_of(kind):
    return KINDS.get(kind, (False, "park", 900, ""))[1]


def is_hard(kind):
    return bool(KINDS.get(kind, (False,))[0])


# --- per-host memory ----------------------------------------------------------

def _path(folder):
    return Path(folder) / "block-memory.json"


def _load(folder):
    try:
        data = json.loads(_path(folder).read_text("utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(folder, data):
    path = _path(folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Unique temp + owner-only mode at creation: concurrent writers (the
    # helper's done report and open_filled both note success) cannot
    # clobber each other's temp, and no process-global umask is borrowed.
    temporary = path.with_name(
        f".{path.name}.{os.getpid()}.{secrets.token_hex(6)}.tmp")
    try:
        handle = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(json.dumps(data, indent=1, sort_keys=True) + "\n")
        desktop.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def host_of(url):
    try:
        return (urlsplit(str(url or "")).hostname or "").lower()
    except ValueError:
        return ""


def note_block(folder, url, kind, *, retry_after=None, headers=None,
               route="walker", now=None):
    """Remember a block and return {kind, strategy, wait_seconds, plain}.

    Repeat blocks of the same kind space out exponentially; a site's own
    Retry-After is always honoured when it asks for longer."""
    if kind not in KINDS:
        kind = "slow_down"
    hard, strategy, base, _words = KINDS[kind]
    now = time.time() if now is None else now
    asked = retry_after if retry_after is not None else retry_after_seconds(
        headers, now)
    host = host_of(url)
    wait = base
    if folder and host:
        data = _load(folder)
        entry = data.setdefault(host, {})
        kinds = entry.setdefault("kinds", {})
        seen = kinds.setdefault(kind, {"count": 0, "first": now})
        seen["count"] = int(seen.get("count") or 0) + 1
        seen["last"] = now
        seen["route"] = route
        wait = min(MAX_DELAY, base * 2 ** (seen["count"] - 1))
        if asked is not None:
            wait = max(wait, asked)
        entry["strategy"] = _strategy_for_entry(entry, now)
        entry["blocked_until"] = max(entry.get("blocked_until") or 0, now + wait)
        entry["last_kind"] = kind
        _save(folder, data)
    elif asked is not None:
        wait = max(wait, asked)
    return {"kind": kind, "hard": hard, "strategy": strategy,
            "wait_seconds": int(wait), "plain": plain(kind), "host": host}


def _live_kinds(entry, now):
    live = {}
    for kind, seen in (entry.get("kinds") or {}).items():
        if kind not in KINDS:
            continue
        age = now - float(seen.get("last") or 0)
        limit = HARD_DECAY_AFTER if is_hard(kind) else DECAY_AFTER
        if age <= limit:
            live[kind] = seen
    return live


def _strategy_for_entry(entry, now):
    live = _live_kinds(entry, now)
    if not live:
        return ""
    # Hardest strategy wins: park > helper-only > official-route > spacing.
    # A soft block seen twice escalates to helper-only: the walker is the
    # thing the site is reacting to, so stop sending it.
    order = ("park", "helper-only", "official-route", "longer-spacing")
    strategies = set()
    for kind, seen in live.items():
        strategy = strategy_of(kind)
        if strategy == "longer-spacing" and int(seen.get("count") or 0) >= 2:
            strategy = "helper-only"
        strategies.add(strategy)
    for strategy in order:
        if strategy in strategies:
            return strategy
    return ""


def strategy_for(folder, url, now=None):
    """{strategy, kind, wait_seconds, plain} remembered for this host.

    Decayed memory (soft after a quiet month, hard spacing after a
    quarter) reports no strategy, so a recovered site is tried normally
    again -- paced as always, never hammered."""
    host = host_of(url)
    if not folder or not host:
        return {"strategy": "", "kind": "", "wait_seconds": 0, "plain": ""}
    now = time.time() if now is None else now
    entry = _load(folder).get(host) or {}
    live = _live_kinds(entry, now)
    if not live:
        return {"strategy": "", "kind": "", "wait_seconds": 0, "plain": ""}
    kind = entry.get("last_kind") if entry.get("last_kind") in live else \
        max(live, key=lambda k: live[k].get("last") or 0)
    wait = max(0, int((entry.get("blocked_until") or 0) - now))
    return {"strategy": _strategy_for_entry(entry, now), "kind": kind,
            "wait_seconds": wait, "plain": plain(kind)}


def note_success(folder, url, *, route="helper", now=None):
    """A form worked here: soft memory clears, hard memory eases.

    One success clears soft kinds; hard kinds need the candidate's own
    browser to succeed twice before the walker is trusted again, and
    spacing ends at once either way."""
    host = host_of(url)
    if not folder or not host:
        return
    now = time.time() if now is None else now
    data = _load(folder)
    entry = data.get(host)
    if not entry:
        return
    kinds = entry.get("kinds") or {}
    for kind in list(kinds):
        if not is_hard(kind):
            del kinds[kind]
        elif route == "helper":
            kinds[kind]["helper_successes"] = \
                int(kinds[kind].get("helper_successes") or 0) + 1
            if kinds[kind]["helper_successes"] >= 2:
                del kinds[kind]
    entry.pop("blocked_until", None)
    if kinds:
        entry["strategy"] = _strategy_for_entry(entry, now)
    else:
        data.pop(host, None)
    _save(folder, data)


def summary(folder, now=None):
    """Plain per-host block state for the dashboard: hosts, kinds,
    strategies and waits only."""
    if not folder:
        return []
    now = time.time() if now is None else now
    out = []
    for host in sorted(_load(folder)):
        state = strategy_for(folder, f"https://{host}/", now)
        if state["strategy"]:
            out.append({"host": host, "kind": state["kind"],
                        "strategy": state["strategy"],
                        "wait_seconds": state["wait_seconds"]})
    return out


# --- official-route preference ------------------------------------------------

ATS_HOSTS = {
    "greenhouse.io": "Greenhouse", "lever.co": "Lever",
    "ashbyhq.com": "Ashby", "myworkdayjobs.com": "Workday",
    "workday.com": "Workday", "smartrecruiters.com": "SmartRecruiters",
    "workable.com": "Workable", "recruitee.com": "Recruitee",
    "personio.com": "Personio", "personio.de": "Personio",
    "bamboohr.com": "BambooHR", "icims.com": "iCIMS",
    "taleo.net": "Taleo", "successfactors.com": "SuccessFactors",
    "successfactors.eu": "SuccessFactors", "jobvite.com": "Jobvite",
    "breezy.hr": "Breezy", "pinpointhq.com": "Pinpoint",
    "teamtailor.com": "Teamtailor", "join.com": "JOIN",
    "rippling.com": "Rippling", "greenhouse.com": "Greenhouse",
}

_STOP = {"the", "a", "an", "and", "of", "for", "in", "at", "to", "job",
         "jobs", "apply", "application", "careers", "career", "hiring",
         "inc", "ltd", "llc", "gmbh", "plc", "company", "group"}


def ats_of(url):
    host = host_of(url)
    for suffix, name in ATS_HOSTS.items():
        if host == suffix or host.endswith("." + suffix):
            return name
    return ""


def _tokens(text):
    words = re.findall(r"[a-z0-9]+", unquote(str(text or "")).lower())
    return {w for w in words if len(w) > 2 and w not in _STOP}


def detect_official(links, *, title="", employer="", current_url=""):
    """The employer's own ATS link for this exact job, or None.

    `links` are dicts {href, text, title, employer} or (href, text)
    pairs from the board page/posting. A switch needs a known ATS host
    and both employer and title matching the posting -- a similar job at
    another employer, or another role at the same employer, is refused.
    The current page itself never counts as its own official route."""
    want_title, want_employer = _tokens(title), _tokens(employer)
    if not want_title or not want_employer:
        return None
    best = None
    for link in links or ():
        if isinstance(link, dict):
            href = str(link.get("href") or link.get("url") or "")
            text = " ".join(str(link.get(k) or "")
                            for k in ("text", "title", "employer", "label"))
        else:
            href, text = str(link[0]), str(link[1] if len(link) > 1 else "")
        ats = ats_of(href)
        if not ats or urlsplit(href).scheme != "https":
            continue
        if current_url and href.rstrip("/") == str(current_url).rstrip("/"):
            continue
        parts = urlsplit(href)
        # H11: the employer must be named by the address itself (host or
        # path), never only by link text a board/attacker can write.
        # Every employer word must appear there, or the joined slug.
        address = _tokens(f"{parts.hostname} {parts.path}")
        slug = re.sub(r"[^a-z0-9]", "", f"{parts.hostname}{parts.path}".lower())
        employer_slug = "".join(sorted(want_employer))
        employer_hit = want_employer & address
        if employer_hit != want_employer and not (
                len(employer_slug) >= 4 and employer_slug in slug):
            continue
        haystack = _tokens(f"{text} {parts.hostname} {parts.path}")
        title_hit = want_title & haystack
        # Title, stronger: every title word for a short title, at least
        # two-thirds (and at least two words) for a longer one.
        needed = len(want_title) if len(want_title) <= 3 else max(
            2, -(-2 * len(want_title) // 3))
        if len(title_hit) < needed:
            continue
        score = len(title_hit) * 2 + len(employer_hit)
        if best is None or score > best["score"]:
            best = {"url": href, "host": host_of(href), "ats": ats,
                    "score": score,
                    "plain": f"This is the same {title} job at {employer} "
                             f"on the employer's own {ats} page, so Visaly "
                             f"applies there instead of through the job board."}
    if best:
        best.pop("score")
    return best


def prefer_official(current_url, links, *, title="", employer="",
                    folder=None, now=None):
    """Official route when it beats the current one, else None.

    Preferred when the current page is not already an ATS, or when this
    host's block memory says official-route/helper-only/park. The
    candidate is told via the returned plain words."""
    official = detect_official(links, title=title, employer=employer,
                               current_url=current_url)
    if not official:
        return None
    if not ats_of(current_url):
        return official
    if folder and strategy_for(folder, current_url, now)["strategy"] in (
            "official-route", "helper-only", "park"):
        return official
    return None
