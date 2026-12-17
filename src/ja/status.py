"""One truthful status per application (Muse Visaly Bit 10).

The card on the form, the Application desk, the autopilot queue and the daily
digest used to each word an application's state in their own way, so they
could disagree — and one of them could say "filled" over a required box that
was parked, unread, stale or contradicted by the review page. This module is
the single reading they all share: given the fill session (Bit 1), its ledger
summary (Bit 2) and its step graph (Bit 7), plus the few live facts a surface
knows (an error, a lost helper, a queue position), it derives one status:

    waiting-login / filling / waiting-ai / slow-portal /
    filled-check / left-for-you / route-stop / expired / error

Hard rule, enforced here so no surface can break it in wording: a status is
only ever ``filled-check`` (the one green, done-sounding state) when nothing
required is parked, unaccounted for or uninspectable, no step is stale, the
review page agrees, and the CV is attached. Anything else that stopped is
``left-for-you`` with the reasons grouped in plain words.

Pure and dependency-light (no database, no clock of its own unless given), so
every surface and every test reads the same truth. The in-page card mirrors
these rules in fill.js, where it must decide before the server is asked; the
wording there is kept to the same headlines.
"""

import hashlib
import re
from datetime import UTC, datetime

from . import fillsession, steps as steps_mod
from .gettoform import ROUTE_STOPS

STATES = ("waiting-login", "filling", "waiting-ai", "slow-portal",
          "filled-check", "left-for-you", "route-stop", "expired", "error")

# tone is what a surface may colour the status: green ("ok") is reserved for
# filled-check alone. An error is never green, a wait is never green.
TONES = {"filled-check": "ok", "filling": "working", "waiting-ai": "working",
         "slow-portal": "working", "waiting-login": "warn",
         "left-for-you": "warn", "route-stop": "warn", "expired": "warn",
         "error": "error"}

GATE_WORDS = {
    "signin": "waiting for you to sign in",
    "sso": "waiting for you to finish signing in through the other service",
    "two_factor": "waiting for the code only you can give",
    "email_code": "waiting for the code or link emailed to you",
    "create_account": "waiting for you to make an account",
    "session_expired": "the site signed you out; waiting for you to sign in again",
    "wrong_account": "signed in with an account that does not look like yours",
    "gate": "waiting for your email, to make you an account",
    "robot": "waiting for you to complete the robot check",
    "consent": "waiting for your consent on the site",
}

ROUTE_WORDS = {
    "already_applied": "Already applied on this site",
    "expired": "This posting has closed",
    "email_apply": "This employer takes applications by email",
    "age_gate": "The site asks you to confirm your age first",
    "paywall": "This job sits behind a paywall",
    "geo_wall": "The site will not show this job from your country",
    "consent_only_accept": "The site's cookie banner is covering the form",
}

# Parked reasons, grouped the way a candidate thinks about them. First match
# wins; the group label is the plain words every surface shows.
_GROUPS = [
    ("attach", r"attach your (cv|cover)|could not attach",
     "A file to attach yourself"),
    ("review", r"review page disagrees|review.*mismatch",
     "The review page disagrees with what was filled"),
    ("stale", r"earlier answer changed|later steps need another check|stale",
     "An earlier answer changed, so later steps need another check"),
    ("signature", r"signature|sign it|sign below",
     "A signature only you can give"),
    ("unread", r"could not read|cannot read|needs your eyes|look inside|"
               r"uninspectable|one way but not another|disagreement",
     "Visaly could not read these boxes"),
    ("robot", r"robot check|captcha|human verification",
     "A robot check only you can complete"),
    ("waiting-ai", r"waiting for the ai",
     "Waiting for the AI"),
    ("ai-failed", r"ai could not help|ai did not answer|did not answer in time",
     "The AI could not answer these"),
    ("choice", r"not one of its choices|none of its choices|only takes one of "
               r"its own suggestions|type and pick",
     "The form's choices do not fit what Visaly knows"),
    ("refused", r"page did not take|form shows an error|refused|rejected",
     "The form would not take Visaly's answer"),
    ("only-you", r"only you know|no saved answer|not in your profile|"
                 r"another person|personal question|sensitive|still need you|"
                 r"required.*(empty|left)|needs? your (own )?answer",
     "Only you know these answers"),
]


def _group_of(reason):
    text = str(reason or "").lower()
    for key, pattern, label in _GROUPS:
        if re.search(pattern, text):
            return key, label
    return "other", "Left for you"


def group_parked(parked):
    """Parked items grouped by plain reason: [{key, label, count, labels,
    more}] — labels capped for display, count always the whole truth, so a
    long list collapses without hiding how long it is."""
    groups, order = {}, []
    for item in parked if isinstance(parked, (list, tuple)) else []:
        if isinstance(item, str):
            item = {"label": item, "reason": ""}
        if not isinstance(item, dict):
            item = {"label": str(item), "reason": ""}
        label = str(item.get("label") or "a question").strip() or "a question"
        key, words = _group_of(item.get("reason"))
        if key not in groups:
            groups[key] = {"key": key, "label": words, "labels": [], "count": 0}
            order.append(key)
        groups[key]["count"] += 1  # two boxes with one label are two questions
        if label not in groups[key]["labels"]:
            groups[key]["labels"].append(label)
    out = []
    for key in order:
        labels = groups[key]["labels"]
        out.append({"key": key, "label": groups[key]["label"],
                    "count": groups[key]["count"], "labels": labels[:5],
                    "more": max(0, groups[key]["count"] - len(labels[:5]))})
    return out


def _parse(stamp):
    try:
        moment = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _blockers(session, parked, needs_cv):
    """Everything that forbids the word "filled": required boxes parked,
    unaccounted for or uninspectable (Bit 2), stale steps and review
    mismatches (Bit 7), a CV that would not attach. Returns plain reasons."""
    reasons = []
    ledger = (session or {}).get("ledger")
    ledger = ledger if isinstance(ledger, dict) else {}
    names = ledger.get("required_unaccounted")
    names = [str(n) for n in names] if isinstance(names, (list, tuple)) else []
    if ledger and (ledger.get("filled_ok") is not True or names):
        # filled_ok absent or contradicted by its own unaccounted list is
        # not proof of filled: only an explicit True with none left counts.
        if ledger.get("filled_ok") is False or names:
            reasons.append("required boxes still need you"
                           + (f": {', '.join(names[:5])}" if names else ""))
    for item in parked if isinstance(parked, (list, tuple)) else []:
        if isinstance(item, dict) and item.get("required") is False:
            continue  # an optional box left empty blocks nothing
        label = item.get("label") if isinstance(item, dict) else item
        reasons.append(f"{label} still needs you")
    graph = (session or {}).get("steps")
    graph = graph if isinstance(graph, dict) else {}
    reasons += steps_mod.graph_verdict(graph).get("reasons") or []
    if needs_cv:
        reasons.append("attach your CV yourself: Visaly could not attach it here")
    # the same blocker can arrive from the ledger, the parked list and the
    # step graph at once; say it once
    return list(dict.fromkeys(reasons))


def _ai_items(ai):
    """AI-written answers, marked as the AI's: [{label, source: "ai"}].
    Accepts labels, or a label -> source map (only model/ai sources count;
    the candidate's own and the worker's rules are never marked AI)."""
    if isinstance(ai, dict):
        labels = [label for label, source in ai.items()
                  if str(source).startswith(("model", "ai"))]
    else:
        labels = list(ai or [])
    return [{"label": str(label), "source": "ai"}
            for label in dict.fromkeys(labels) if str(label).strip()]


def _progress(session):
    graph = (session or {}).get("steps") or {}
    line = steps_mod.graph_summary(graph) if graph else ""
    return line or str((session or {}).get("step") or "")


def derive(session=None, *, parked=None, ai=None, error="", connected=True,
           route="", gate_kind="", slow=False, needs_cv=False, waiting_ai=0,
           queue=None, now=None, trust=None):
    """The one status. `session` is a fillsession record (or None); the rest
    are live facts only the calling surface knows. Returns a plain dict every
    surface renders as-is: state, headline, detail, tone, needs_you, actions,
    parked groups, AI-marked answers, blockers, progress and a fingerprint
    for no-nagging (same state + same reasons = same fingerprint)."""
    session = session if isinstance(session, dict) else {}
    state = session.get("state") if isinstance(session.get("state"), str) else ""
    parked = parked if parked is not None else session.get("parked")
    parked = list(parked) if isinstance(parked, (list, tuple)) else []
    trust = trust if isinstance(trust, dict) else None
    queue = queue if isinstance(queue, dict) else None
    waiting_ai = waiting_ai if isinstance(waiting_ai, int) \
        and not isinstance(waiting_ai, bool) and waiting_ai > 0 else 0
    ledger = session.get("ledger")
    ledger = ledger if isinstance(ledger, dict) else {}
    if slow is False and isinstance(ledger.get("timing"), dict):
        slow = bool(ledger["timing"].get("slow"))
    route = route or (str(session.get("gate_kind") or "")[6:]
                      if str(session.get("gate_kind") or "").startswith("route:")
                      else "")
    gate_kind = gate_kind or (session.get("gate_kind")
                              if session.get("gate_kind") in fillsession.REASONS
                              else "")
    blockers = _blockers(session, parked, needs_cv)
    # Bit 18: the pre-submit trust check's blockers are this model's
    # blockers — a surface cannot say "filled"/"ready" over a stale
    # review, a missing CV, unresolved validation or a declaration that
    # appears ticked without the candidate.
    if trust:
        trust_blockers = trust.get("blockers")
        blockers = list(dict.fromkeys(blockers + (
            [str(b) for b in trust_blockers]
            if isinstance(trust_blockers, (list, tuple)) else [])))
        if trust.get("ready") is not True and not trust_blockers:
            blockers.append("the final check is not ready yet")
    groups = group_parked(parked)
    ai_items = _ai_items(ai)
    progress = _progress(session)
    now = now or datetime.now(UTC)
    host = session.get("host") or ""

    def done(name, headline, detail, actions, needs_you):
        fingerprint = _fingerprint(name, gate_kind, route, groups, blockers)
        return {"state": name, "headline": headline, "detail": detail,
                "tone": TONES[name], "needs_you": needs_you,
                "actions": actions, "parked": groups,
                "parked_count": sum(g["count"] for g in groups),
                "ai": ai_items, "blockers": blockers, "progress": progress,
                "host": host, "gate_kind": gate_kind or None,
                "route": route or None, "slow": bool(slow),
                "fingerprint": fingerprint,
                "trust": ({"ready": bool(trust.get("ready")),
                           "headline": trust.get("headline") or "",
                           "blockers": trust.get("blockers") or [],
                           "warnings": trust.get("warnings") or [],
                           "counts": trust.get("counts") or {},
                           "fingerprint": trust.get("fingerprint")}
                          if trust else None)}

    ai_note = (f"{len(ai_items)} answer{'s' if len(ai_items) != 1 else ''} "
               "written by the AI are marked: check or edit them before you "
               "submit." if ai_items else "")

    if not connected:
        return done("error", "Visaly's helper is not connected",
                    "Nothing is being filled right now, and nothing has been "
                    "sent. Open Visaly on your computer; this form resumes "
                    "from where it stopped.", ["resume", "dismiss"], True)
    if error or state == "error":
        return done("error", "Something stopped this application",
                    (str(error or session.get("reason") or
                         "Visaly hit a problem it could not get past.")
                     + " Nothing was sent. Try again, or open the form and "
                       "finish it yourself."),
                    ["retry", "open", "dismiss"], True)
    if route:
        detail = ROUTE_STOPS.get(route) or str(session.get("reason") or "")
        actions = ["open", "dismiss"]
        if route == "email_apply":
            actions = ["mail", "dismiss"]
        elif route in ("age_gate", "consent_only_accept"):
            actions = ["resume", "dismiss"]
        return done("route-stop",
                    ROUTE_WORDS.get(route, "Visaly cannot fill this one"),
                    detail or "Visaly has left this one for you.",
                    actions, route not in ("already_applied", "expired"))
    if state == "expired":
        return done("expired", "This wait has expired",
                    "Visaly waited a week and has stopped watching this "
                    "form. Your answers are kept: open the form and Visaly "
                    "fills it in from them, with nothing re-asked.",
                    ["resume", "dismiss"], True)
    required_parked = any(
        not (isinstance(p, dict) and p.get("required") is False) for p in parked)
    if state == "parked" or (blockers or required_parked) and state not in (
            "ready", "filling", "verifying"):
        # Parked, or stopped with blockers: left for the candidate, never
        # dressed as waiting (for a login/AI) or filled. While filling is
        # genuinely under way the blockers are not final yet.
        count = sum(g["count"] for g in groups)
        headline = (f"{count} question{'s' if count != 1 else ''} need"
                    f"{'' if count != 1 else 's'} you" if count
                    else "Left for you to finish")
        detail = "; ".join(blockers[:4]) + ("." if blockers else "")
        if not detail:
            detail = str(session.get("reason") or
                         "Visaly could not finish this form itself.")
        if progress:
            detail = (detail + " " + progress + ".").strip()
        if ai_note:
            detail = (detail + " " + ai_note).strip()
        if "Nothing was sent" not in detail:
            detail = (detail + " Nothing was sent.").strip()
        actions = ["answer", "open", "forget-learning", "dismiss"] if count \
            else ["open", "retry", "forget-learning", "dismiss"]
        return done("left-for-you", headline, detail, actions, True)
    if state in fillsession.WAITING or (
            gate_kind and state in ("ready", "filling", "verifying")):
        kind = gate_kind or "signin"
        waiting = GATE_WORDS.get(kind, GATE_WORDS["signin"])
        detail = fillsession.REASONS.get(kind, fillsession.REASONS["signin"])
        updated = _parse(session.get("updated_at") or session.get("notified_at"))
        if updated and (now - updated).total_seconds() >= 3600:
            detail += (" It has been waiting a while; there is no hurry and "
                       "nothing to tell Visaly — it resumes by itself "
                       "whenever you get through, for up to a week.")
        if queue and queue.get("total", 1) > 1:
            detail += (f" {queue['total']} applications wait for the same "
                       f"sign-in{(' on ' + queue['host']) if queue.get('host') else ''}; "
                       f"this is number {queue.get('position', 1)} and they "
                       "are filled in that order once you are in.")
        return done("waiting-login",
                    f"Waiting for you: {waiting}", detail,
                    ["resume", "dismiss"], True)
    if waiting_ai and state in ("ready", "filling", "verifying",
                                "waiting-login", "waiting-user"):
        return done("waiting-ai",
                    f"Waiting for the AI to answer {waiting_ai} "
                    f"question{'s' if waiting_ai != 1 else ''}",
                    "Visaly fills them in by itself when the AI is free. "
                    "Nothing is sent meanwhile.", ["dismiss"], False)
    if state in ("ready", "filling", "verifying"):
        where = f" {progress}." if progress else ""
        if slow:
            return done("slow-portal", "This site is slow; Visaly is still filling",
                        "The form is taking longer than usual to draw."
                        + where + " Nothing is wrong with your answers, and "
                        "nothing has been sent.", ["dismiss"], False)
        return done("filling", "Visaly is filling in the form",
                    ("Working through it now." + where +
                     " It never presses Submit.").strip(),
                    ["dismiss"], False)
    if state == "done":
        detail = "Check everything, then press Submit yourself: Visaly never " \
                 "presses it."
        if trust and trust.get("ready"):
            detail = trust["headline"] + ". " + detail
            if trust.get("warnings"):
                detail += " " + trust["warnings"][0]
        if progress:
            detail = progress + ". " + detail
        if ai_note:
            detail += " " + ai_note
        if slow:
            detail += (" This site was slow to draw its form, so filling "
                       "took longer than usual.")
        optional = sum(g["count"] for g in groups)
        if optional:
            detail += (f" {optional} optional question"
                       f"{'s were' if optional != 1 else ' was'} left empty.")
        return done("filled-check", "Filled — check before you submit",
                    detail, ["open", "forget-learning", "dismiss"], True)
    # An unknown or missing state is not work under way and not filled:
    # say so plainly and leave it with the candidate.
    return done("left-for-you", "Left for you to finish",
                str(session.get("reason") or
                    "Visaly does not know where this application stands.")
                + " Nothing was sent.",
                ["open", "retry", "forget-learning", "dismiss"], True)


def _fingerprint(state, gate_kind, route, groups, blockers):
    """Same state + same reasons = same fingerprint, so a surface can tell a
    repeat (never re-send, never re-nag) from a change (say it once). Slow is
    deliberately absent: a portal being slow is named once, inside the
    message that was already due, not as a new message of its own."""
    # slow-portal is filling, said honestly: same fingerprint, no re-nag
    parts = ["filling" if state == "slow-portal" else state,
             gate_kind or "", route or ""]
    parts += [f"{g['key']}:{','.join(sorted(g['labels']))}:{g['count']}"
              for g in groups]
    parts += sorted(blockers)
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:16]


def changed(previous_fingerprint, status):
    """Should this status be told to the candidate? Only when it is not the
    same state with the same reasons as last time they were told."""
    return bool(status) and status.get("fingerprint") != previous_fingerprint


def queue_positions(sessions):
    """{app_id: {position, total, host}} for applications waiting on the same
    portal sign-in, oldest first — the order one login unblocks them in."""
    by_host = {}
    for session in sessions if isinstance(sessions, (list, tuple)) else []:
        if isinstance(session, dict) and session.get("state") in fillsession.WAITING:
            by_host.setdefault(session.get("host") or "", []).append(session)
    out = {}
    for host, waiting in by_host.items():
        waiting.sort(key=lambda s: (s.get("created_at") or "", s.get("app_id") or ""))
        for index, session in enumerate(waiting, 1):
            out[session.get("app_id")] = {"position": index,
                                          "total": len(waiting), "host": host}
    return out


def group_digest(items):
    """One message per application state change, grouped for the digest.

    `items` are {app_id, company, title, status, told_fingerprint?} — an item
    whose fingerprint matches what the candidate was already told is dropped
    (no nagging repeats), duplicates of one application collapse to its
    latest status, and waiting-login items sharing a portal become one
    grouped message naming every application behind that one sign-in.
    Returns [{key, headline, lines: [str], app_ids}]."""
    latest = {}
    for item in items if isinstance(items, (list, tuple)) else []:
        if not isinstance(item, dict):
            continue
        status = item.get("status")
        status = status if isinstance(status, dict) else {}
        if not changed(item.get("told_fingerprint"), status):
            continue
        latest[item.get("app_id")] = item
    groups, order = {}, []
    for item in latest.values():
        status = item["status"]
        if status["state"] == "waiting-login":
            key = ("waiting-login", status.get("host") or item.get("app_id"))
        elif status["state"] == "left-for-you":
            key = ("left-for-you",
                   status["parked"][0]["key"] if status.get("parked") else "other")
        else:
            key = (status["state"], item.get("app_id"))
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(item)
    out = []
    for key in order:
        members = groups[key]
        first = members[0]["status"]
        if key[0] == "waiting-login" and len(members) > 1:
            names = ", ".join(
                f"{m.get('company') or 'an application'}"
                f"{' — ' + m['title'] if m.get('title') else ''}"
                for m in members)
            out.append({
                "key": "waiting-login:" + str(key[1]),
                "headline": f"Sign in once{(' on ' + key[1]) if key[1] else ''}: "
                            f"{len(members)} applications are waiting",
                "lines": [f"{names}. {first['detail']}"],
                "app_ids": [m.get("app_id") for m in members],
            })
            continue
        for item in members:
            status = item["status"]
            who = item.get("company") or "An application"
            if item.get("title"):
                who += f" — {item['title']}"
            lines = [f"{who}: {status['headline']}. {status['detail']}"]
            for group in status.get("parked") or []:
                shown = "; ".join(group["labels"])
                if group["more"]:
                    shown += f"; and {group['more']} more"
                lines.append(f"  {group['label']} ({group['count']}): {shown}")
            out.append({"key": f"{status['state']}:{item.get('app_id')}",
                        "headline": status["headline"], "lines": lines,
                        "app_ids": [item.get("app_id")]})
    return out
