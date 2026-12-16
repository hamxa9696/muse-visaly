"""Live proof: measured runs on real forms, structure only (Bit 11).

Bits 1-10 are proven on fixtures. Bit 11 proves them on live forms the
candidate genuinely wants, on the candidate's own computer, without ever
sending anything. This module is the measuring instrument for that proof:

- a *scorecard* per run: which system/host, how many fields were found,
  filled, parked, corrected by the candidate, or required-but-unaccounted,
  how long it took, where it stalled, which bit it exercised, and how it
  ended. Counts are derived from the fill session (Bit 1), its ledger
  summary (Bit 2), its step graph (Bit 7) and the field-event record
  wherever possible; the candidate only adds what Visaly cannot know —
  how many filled answers they had to correct, and which failure category
  (if any) describes what went wrong.
- an anonymised *structure snapshot* of a form that failed, and a converter
  that turns it into a form-zoo fixture skeleton, so a live failure becomes
  a permanent regression test instead of a story.

Privacy, same discipline as Bit 9 structure learning: no answers, no
candidate values, no prose, no screenshots, and no URLs — host only, with
any path/query/token discarded on the way in. Employer label wording is
genericised (a known safe question kind becomes its generic name, anything
else becomes "Question N"); the original wording survives only as a hash,
and not even that for sensitive or leak-shaped labels. Options are
genericised too ("Option 1", ...), except a plain Yes/No pair. There is
deliberately no free-text note field anywhere here: a note is where an
answer, an email address or a token would eventually hide. Everything is
stored locally in the candidate's own ``profile.db``; exporting is a file
the candidate chooses to send, and the export is scrub-checked before it
is handed back.
"""

import hashlib
import json
import re
from collections import Counter
from datetime import UTC, datetime
from urllib.parse import urlsplit

from . import structure
from .db import transaction

# The fixed failure taxonomy. One category per run: where it first went
# wrong (or where it spent its trouble), in plain words a candidate can
# pick without knowing the internals.
FAILURES = {
    "login": "Sign-in, SSO, code, account creation, session expiry or the "
             "wrong account stood between Visaly and the form.",
    "consent": "A cookie/consent banner, overlay or similar wall blocked "
               "or covered the form.",
    "overlay": "A non-consent overlay (chat, newsletter, survey, app "
               "prompt) blocked the form or the Apply route.",
    "discovery": "Visaly could not find the form, the Apply route, or a "
                 "control that was there (missed, unread or uninspectable).",
    "driver": "Visaly found the control but could not operate it (dropdown, "
              "datepicker, upload, rich text, drawn control refused it).",
    "understanding": "Visaly read the question but matched the wrong answer "
                     "or no answer (wording, choices, language).",
    "validation": "The form refused a filled answer (format, required, "
                  "dependent choice, server-side error).",
    "review": "The review/summary step disagreed with what was filled, or "
              "a later step went stale after an earlier answer changed.",
    "vision": "A control needed vision rescue and it failed, was "
              "unavailable, or identified the wrong thing.",
    "slow": "The portal was too slow, timed out, or stalled; filling did "
            "not finish in reasonable time.",
    "other": "Something else. Record the counts honestly; the snapshot "
             "carries the structure for diagnosis.",
}

# How a proof run ended: the Bit 10 truthful states that end a run.
OUTCOMES = ("filled-check", "left-for-you", "route-stop", "expired", "error")

# Which bit a run exercised. "general" for an ordinary form; bitN when the
# run was chosen to prove that bit (see docs/LIVE-PROOF.md).
FEATURES = {"general"} | {f"bit{n}" for n in range(1, 19)}
FEATURE_ALIASES = {
    "login-resume": "bit1", "completeness": "bit2", "zoo": "bit3",
    "understanding": "bit4", "speed": "bit5", "consent-overlay-apply": "bit6",
    "multi-step": "bit7", "vision": "bit8", "structure-learning": "bit9",
    "truthful-status": "bit10", "live-proof": "bit11",
}

ATS_NAMES = ("greenhouse", "lever", "ashby", "workday", "smartrecruiters",
             "icims", "taleo", "successfactors", "workable", "bamboohr",
             "other", "unknown")
_ATS_HINTS = [
    ("greenhouse", ("greenhouse.io", "greenhouse")),
    ("lever", ("lever.co", "lever")),
    ("ashby", ("ashbyhq.com", "ashby")),
    ("workday", ("myworkdayjobs.com", "workday")),
    ("smartrecruiters", ("smartrecruiters.com", "smartrecruiters")),
    ("icims", ("icims.com", "icims")),
    ("taleo", ("taleo.net", "taleo")),
    ("successfactors", ("successfactors", "sapsf")),
    ("workable", ("workable.com", "workable")),
    ("bamboohr", ("bamboohr.com", "bamboohr")),
]

CONTROL_KINDS = {"text", "textarea", "richtext", "select", "combobox",
                 "radio", "checkbox", "switch", "slider", "number", "date",
                 "file", "tel", "email", "url", "signature", "unknown"}
_KIND_ALIASES = {"range": "slider", "listbox": "combobox", "dropdown": "select",
                 "upload": "file", "check": "checkbox", "checks": "checkbox",
                 "buttons": "radio", "editor": "richtext", "phone": "tel"}
DISPOSITIONS = {"filled", "parked", "uninspectable", "honeypot",
                "not-a-question", "changed", "refused", "kept", "unknown"}
_DISPOSITION_ALIASES = {"left": "parked", "verified": "filled"}

# Generic names for the safe question kinds (Bit 9's allowlist). Anything
# outside it is "Question N": the employer's wording never leaves.
GENERIC_LABELS = {
    "first_name": "First name", "last_name": "Last name",
    "full_name": "Full name", "email": "Email", "phone": "Phone",
    "linkedin": "LinkedIn", "website": "Website", "location": "Location",
    "located_in": "Located in", "relocation": "Relocation",
    "previous": "Previous employer", "office": "Office",
    "notice": "Notice period", "start_date": "Start date",
    "total_years": "Years of experience", "source": "Source",
    "current_company": "Current employer", "current_title": "Current title",
    "education_level": "Education level", "school": "School",
    "field_of_study": "Field of study", "graduation_year": "Graduation year",
    "language_level": "Language level", "languages": "Languages",
    "address": "Address", "country_of_residence": "Country of residence",
    "over_18": "Over 18", "travel": "Willing to travel",
    "driving_licence": "Driving licence", "shifts": "Shifts",
    "full_time": "Full time", "currently_employed": "Currently employed",
    "referral": "Referral",
}

SNAPSHOT_FORMAT = "visaly-live-proof-snapshot"
SNAPSHOT_VERSION = 1
MAX_CONTROLS = 120
MAX_COUNT = 10000


def ats_of(host):
    """The ATS a host belongs to, from the host name alone."""
    host = str(host or "").lower()
    for name, hints in _ATS_HINTS:
        if any(hint in host for hint in hints):
            return name
    return "unknown"


def clean_host(value):
    """A host name from a host or a full URL. Path, query, fragment, port
    and any token in them are discarded here and never stored. Raises
    ValueError for anything that is not a plain site name."""
    text = str(value or "").strip()
    if not text:
        return ""
    if "://" in text or "/" in text or "?" in text or "#" in text:
        text = urlsplit(text if "://" in text else "//" + text).hostname or ""
    host = structure.valid_host(text)
    if not host:
        raise ValueError("That is not a site name. Give the site only, "
                         "for example boards.greenhouse.io — never a link "
                         "with a code in it.")
    return host


def _feature(value):
    feature = FEATURE_ALIASES.get(str(value or "general").strip().lower(),
                                  str(value or "general").strip().lower())
    if feature not in FEATURES:
        raise ValueError("Feature must be 'general' or bit1 to bit18 "
                         f"(got {value!r}).")
    return feature


def _failure(value):
    failure = str(value or "").strip().lower()
    if failure and failure not in FAILURES:
        raise ValueError("Failure category must be one of: "
                         + ", ".join(FAILURES) + f" (got {value!r}).")
    return failure


def _count(name, value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) \
            or not 0 <= value <= MAX_COUNT:
        raise ValueError(f"{name} must be a whole number from 0 to {MAX_COUNT}.")
    return value


def _app_ref(app_id):
    """An application as a short hash: runs of the same application group
    together in the scorecard without the internal id leaving."""
    return hashlib.sha256(str(app_id).encode("utf-8")).hexdigest()[:12] \
        if app_id else ""


def _elapsed(session, ledger):
    timing = ledger.get("timing") if isinstance(ledger, dict) else None
    if isinstance(timing, dict) and isinstance(timing.get("total_ms"), (int, float)):
        return max(0.0, min(float(timing["total_ms"]) / 1000.0, 86400.0))
    try:
        start = datetime.fromisoformat(str(session.get("created_at")))
        end = datetime.fromisoformat(str(session.get("updated_at")))
        seconds = (end - start).total_seconds()
    except (TypeError, ValueError):
        return None
    return round(max(0.0, min(seconds, 7 * 86400.0)), 1) if seconds >= 0 else None


def derive(session, events=None):
    """Scorecard counts derived from a fill session + field events.

    Pure: the same reading the card shows (Bit 10 status), counted.
    A run recorded while still waiting/filling ends, for proof purposes,
    as left-for-you: it has not reached filled-check, and the scorecard
    must never claim it did."""
    from . import status as status_mod  # noqa: PLC0415 - avoids a cycle

    session = session or {}
    ledger = session.get("ledger") or {}
    counts = ledger.get("counts") or {}
    filled_labels = session.get("filled") or []
    parked_items = session.get("parked") or []
    filled = counts.get("filled", len(filled_labels))
    parked = len(ledger.get("parked") or parked_items)
    found = ledger.get("questions") or (filled + parked)
    required = len(ledger.get("required_unaccounted") or [])
    changed = {event.get("field_key") or event.get("label")
               for event in (events or []) if event.get("outcome") == "changed"}
    state = status_mod.derive(session)["state"]
    outcome = state if state in OUTCOMES else "left-for-you"
    host = structure.valid_host(session.get("host") or "")
    return {
        "host": host, "ats": ats_of(host), "outcome": outcome,
        "found": int(found), "filled": int(filled), "parked": int(parked),
        "wrong": len(changed), "required_unaccounted": int(required),
        "elapsed_s": _elapsed(session, ledger),
        "stalls": max(0, int(session.get("attempts") or 1) - 1),
    }


def _session_and_events(folder, app_id):
    from . import fillsession  # noqa: PLC0415

    session = fillsession.get(folder, app_id)
    events = []
    try:
        with transaction(folder) as connection:
            run = connection.execute(
                "SELECT id FROM form_runs WHERE app_id=? ORDER BY id DESC LIMIT 1",
                (str(app_id),)).fetchone()
            if run:
                events = [dict(row) for row in connection.execute(
                    "SELECT * FROM field_events WHERE run_id=? ORDER BY id",
                    (run[0],)).fetchall()]
    except Exception:  # noqa: BLE001 - derivation degrades, recording must not
        events = []
    return session, events


def latest_app(folder):
    """The most recently touched fill session's application id, or "".
    Lets the candidate record/snapshot the run they just watched without
    hunting for an internal id."""
    try:
        with transaction(folder) as connection:
            row = connection.execute(
                "SELECT app_id FROM fill_sessions"
                " ORDER BY updated_at DESC, app_id LIMIT 1").fetchone()
            return row[0] if row else ""
    except Exception:  # noqa: BLE001
        return ""


def record(folder, app_id="", host="", url="", ats="", feature="general",
           failure="", outcome="", found=None, filled=None, parked=None,
           wrong=None, required_unaccounted=None, elapsed_s=None,
           stalls=None, now=None):
    """Record one live-proof run. Anything not given is derived from the
    application's fill session/ledger/events when ``app_id`` is given;
    explicit values (the candidate's correction count, the failure
    category) always win. Returns the stored row."""
    derived = {}
    if app_id:
        session, events = _session_and_events(folder, app_id)
        if session is None and not (host or url):
            raise ValueError("No fill session for that application yet. "
                             "Open the form with Visaly first, or record "
                             "the run with --host and the counts.")
        derived = derive(session, events) if session else {}
    host = clean_host(host or url) if (host or url) else derived.get("host", "")
    ats = str(ats or "").strip().lower() or derived.get("ats") or ats_of(host)
    if ats not in ATS_NAMES:
        raise ValueError("ATS must be one of: " + ", ".join(ATS_NAMES) + ".")
    outcome = str(outcome or "").strip().lower() or derived.get("outcome", "")
    if outcome not in OUTCOMES:
        raise ValueError("Outcome must be one of: " + ", ".join(OUTCOMES)
                         + " (or give --app so it is derived).")
    values = {}
    for name, given in (("found", found), ("filled", filled),
                        ("parked", parked), ("wrong", wrong),
                        ("required_unaccounted", required_unaccounted),
                        ("stalls", stalls)):
        values[name] = _count(name, given)
        if values[name] is None:
            values[name] = int(derived.get(name) or 0)
    if elapsed_s is None:
        elapsed_s = derived.get("elapsed_s")
    if elapsed_s is not None:
        if isinstance(elapsed_s, bool) \
                or not isinstance(elapsed_s, (int, float)) \
                or not 0 <= float(elapsed_s) <= 7 * 86400:
            raise ValueError("Elapsed seconds must be between 0 and a week.")
        elapsed_s = round(float(elapsed_s), 1)
    if values["filled"] > values["found"] and values["found"]:
        raise ValueError("Filled cannot be more than found. Check the counts.")
    if values["wrong"] > values["filled"] and values["filled"]:
        raise ValueError("Corrected (wrong) cannot be more than filled.")
    row = {
        "recorded_at": (now or datetime.now(UTC)).isoformat(timespec="seconds"),
        "app_ref": _app_ref(app_id), "host": host, "ats": ats,
        "feature": _feature(feature), "failure": _failure(failure),
        "outcome": outcome, "elapsed_s": elapsed_s, **values,
    }
    with transaction(folder) as connection:
        cursor = connection.execute(
            "INSERT INTO live_proof_runs(recorded_at, app_ref, host, ats,"
            " feature, failure, outcome, found, filled, parked, wrong,"
            " required_unaccounted, elapsed_s, stalls)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            tuple(row[name] for name in (
                "recorded_at", "app_ref", "host", "ats", "feature", "failure",
                "outcome", "found", "filled", "parked", "wrong",
                "required_unaccounted", "elapsed_s", "stalls")))
        row["id"] = cursor.lastrowid
    return row


def list_runs(folder, limit=100):
    limit = max(1, min(int(limit), 1000))
    with transaction(folder) as connection:
        return [dict(row) for row in connection.execute(
            "SELECT * FROM live_proof_runs ORDER BY id DESC LIMIT ?",
            (limit,)).fetchall()]


def summary(folder, runs=None):
    """Totals over the scorecard: the numbers Bit 12 will be planned from."""
    runs = list_runs(folder, limit=1000) if runs is None else runs
    found = sum(int(r["found"]) for r in runs)
    filled = sum(int(r["filled"]) for r in runs)
    return {
        "runs": len(runs), "found": found, "filled": filled,
        "parked": sum(int(r["parked"]) for r in runs),
        "wrong": sum(int(r["wrong"]) for r in runs),
        "required_unaccounted": sum(int(r["required_unaccounted"]) for r in runs),
        "fill_rate": round(filled / found, 3) if found else None,
        "by_outcome": dict(Counter(r["outcome"] for r in runs)),
        "by_failure": dict(Counter(r["failure"] or "none" for r in runs)),
        "by_ats": dict(Counter(r["ats"] for r in runs)),
        "by_feature": dict(Counter(r["feature"] for r in runs)),
        "hosts": sorted({r["host"] for r in runs if r["host"]}),
    }


def _safe(value):
    """A stored string as it may appear in an export. Record-time
    validation should make this a no-op; a poisoned row is redacted,
    never exported."""
    text = str(value or "")
    if structure.LEAK.search(text) or "|" in text or "\n" in text:
        return "[removed]"
    return text


def export_markdown(folder, limit=100):
    """The plain markdown summary the candidate sends back. Structure and
    counts only; scrub-checked as a whole before it is returned."""
    runs = list(reversed(list_runs(folder, limit=limit)))
    totals = summary(folder, runs=runs)
    lines = [
        "# Visaly live proof — scorecard",
        "",
        "Structure and counts only: no answers, no names, no links. "
        "Host names and the fixed failure categories are all that leave "
        "this computer, in a file the candidate chose to send.",
        "",
        f"Runs: {totals['runs']} · fields found {totals['found']} · "
        f"filled {totals['filled']} · parked {totals['parked']} · "
        f"corrected by candidate {totals['wrong']} · "
        f"required unaccounted {totals['required_unaccounted']}"
        + (f" · fill rate {totals['fill_rate']:.0%}"
           if totals["fill_rate"] is not None else ""),
        "",
        "| # | Date | Site | System | Bit | Outcome | Found | Filled | "
        "Parked | Corrected | Required unaccounted | Time | Stalls | Failure |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for index, run in enumerate(runs, 1):
        elapsed = run["elapsed_s"]
        lines.append(
            f"| {index} | {_safe(run['recorded_at'])[:10]} | "
            f"{_safe(run['host']) or '—'} | {_safe(run['ats'])} | "
            f"{_safe(run['feature'])} | {_safe(run['outcome'])} | "
            f"{int(run['found'])} | {int(run['filled'])} | "
            f"{int(run['parked'])} | {int(run['wrong'])} | "
            f"{int(run['required_unaccounted'])} | "
            f"{f'{elapsed:.0f}s' if elapsed is not None else '—'} | "
            f"{int(run['stalls'])} | {_safe(run['failure']) or '—'} |")
    present = sorted({r["failure"] for r in runs if r["failure"] in FAILURES})
    if present:
        lines += ["", "Failure categories used:"]
        lines += [f"- **{name}** — {FAILURES[name]}" for name in present]
    lines += ["", "Next: failures become zoo fixtures from structure "
                  "snapshots (`ja forms live-proof snapshot`), then Bit 12 "
                  "hardens against this evidence. Nothing was submitted "
                  "by Visaly during proof runs unless the candidate "
                  "pressed Submit themselves.", ""]
    text = "\n".join(lines)
    if structure.LEAK.search(text):
        raise ValueError("The export did not pass the privacy check and "
                         "was not made.")
    return text


# ------------------------------------------------- failure -> fixture

def _category(label):
    """The safe question kind of a label, or "". Lazy imports: the
    scorecard must work even where the matcher cannot load."""
    if not label or structure.NEVER_LABEL.search(label) \
            or structure.LEAK.search(label):
        return ""
    try:
        from . import screening, understand  # noqa: PLC0415
        from .portal import input_key  # noqa: PLC0415

        category = screening.rule_category(input_key(label)) \
            or understand.classify(label, {})[0]
    except Exception:  # noqa: BLE001
        return ""
    return category if category in structure.SAFE_CATEGORIES else ""


def _kind(value):
    kind = _KIND_ALIASES.get(str(value or "text").strip().lower(),
                             str(value or "text").strip().lower())
    return kind if kind in CONTROL_KINDS else "unknown"


def _generic_options(options, kind):
    texts = [str(o.get("text") if isinstance(o, dict) else o).strip()
             for o in (options or [])][:50]
    texts = [t for t in texts if t]
    if texts and {t.lower() for t in texts} <= {"yes", "no"}:
        return [t.title() for t in texts], len(texts)
    count = len(texts)
    if not count and kind in ("select", "combobox", "radio", "checkbox"):
        count = 2
    return [f"Option {n}" for n in range(1, min(count, 12) + 1)], count


def snapshot(controls, host="", ats="", failure="", feature="general",
             now=None):
    """An anonymised structure snapshot of one form.

    Input controls are read through an allowlist (label, kind/type,
    required, options, disposition/outcome, reason_code, kit): a value or
    answer key in the input is never read, let alone copied. Password and
    robot/sign-in controls are dropped outright. Employer wording is
    genericised; see the module docstring for the exact decision."""
    host = clean_host(host) if host else ""
    ats = str(ats or "").strip().lower() or ats_of(host)
    if ats not in ATS_NAMES:
        raise ValueError("ATS must be one of: " + ", ".join(ATS_NAMES) + ".")
    out, used = [], Counter()
    for raw in list(controls or [])[:MAX_CONTROLS]:
        if not isinstance(raw, dict):
            continue
        label = str(raw.get("label") or "")[:300]
        kind = _kind(raw.get("kind") or raw.get("type"))
        if kind == "unknown" and str(raw.get("kind") or raw.get("type") or "") \
                .strip().lower() == "password":
            continue  # a password box is never structure to capture
        if re.search(r"password|passcode|captcha|robot|one.time|"
                     r"verification code|security code", label, re.I):
            continue
        if kind == "unknown" and re.search(r"signature|sign below", label, re.I):
            kind = "signature"
        category = _category(label)
        if kind == "signature":
            generic, category = "Signature", ""
        elif kind == "file" and re.search(r"resume|\bcv\b", label, re.I):
            generic, category = "Resume", ""
        elif kind == "file" and re.search(r"cover letter", label, re.I):
            generic, category = "Cover letter", ""
        elif category:
            generic = GENERIC_LABELS[category]
        else:
            generic = f"Question {len(out) + 1}"
        used[generic] += 1
        if used[generic] > 1:
            generic = f"{generic} {used[generic]}"
        disposition = _DISPOSITION_ALIASES.get(
            str(raw.get("disposition") or raw.get("outcome") or "unknown")
            .strip().lower(),
            str(raw.get("disposition") or raw.get("outcome") or "unknown")
            .strip().lower())
        options, option_count = _generic_options(raw.get("options"), kind)
        kit = str(raw.get("kit") or "")
        out.append({
            "label": generic, "category": category, "kind": kind,
            "required": bool(raw.get("required")),
            "options": options, "option_count": option_count,
            "disposition": disposition if disposition in DISPOSITIONS else "unknown",
            "reason_code": re.sub(r"[^a-z_]", "",
                                  str(raw.get("reason_code") or "").lower())[:30],
            "kit": kit if re.fullmatch(r"[0-9a-f]{16}", kit) else "",
            "fingerprint": structure.wording_fingerprint(label)
            if label and not structure.NEVER_LABEL.search(label)
            and not structure.LEAK.search(label) else "",
        })
    snap = {
        "format": SNAPSHOT_FORMAT, "version": SNAPSHOT_VERSION,
        "created": (now or datetime.now(UTC)).date().isoformat(),
        "host": host, "ats": ats, "feature": _feature(feature),
        "failure": _failure(failure), "controls": out,
    }
    scrubbed = [{k: v for k, v in c.items() if k != "fingerprint"}
                for c in out]
    if structure.LEAK.search(json.dumps(scrubbed)):
        raise ValueError("The snapshot did not pass the privacy check and "
                         "was not made.")
    return snap


def snapshot_for_app(folder, app_id, failure="", feature="general"):
    """A snapshot from what Visaly already recorded for an application:
    field events (label/kind/outcome) plus the session's parked/filled
    labels and ledger required flags. No new page reading, no values."""
    session, events = _session_and_events(folder, app_id)
    if session is None and not events:
        raise ValueError("Nothing recorded for that application yet. Open "
                         "the form with Visaly first.")
    required = {item.get("label"): bool(item.get("required"))
                for item in ((session or {}).get("ledger") or {}).get("parked") or []}
    controls, seen = [], set()
    for event in events:
        label = event.get("label") or ""
        if label in seen:
            continue
        seen.add(label)
        controls.append({"label": label, "kind": event.get("kind"),
                         "outcome": event.get("outcome"),
                         "reason_code": event.get("reason") or "",
                         "kit": event.get("kit") or "",
                         "required": required.get(label, False)})
    for label in (session or {}).get("filled") or []:
        if label not in seen:
            seen.add(label)
            controls.append({"label": label, "kind": "text",
                             "disposition": "filled"})
    for item in (session or {}).get("parked") or []:
        label = item.get("label") or ""
        if label and label not in seen:
            seen.add(label)
            controls.append({"label": label, "kind": "text",
                             "disposition": "parked",
                             "required": required.get(label, False)})
    if not controls:
        raise ValueError("No fields were recorded for that application, so "
                         "there is no structure to snapshot.")
    return snapshot(controls, host=(session or {}).get("host") or "",
                    failure=failure, feature=feature)


_FICTIONAL = {
    "first_name": "Alex", "last_name": "Rivera", "full_name": "Alex Rivera",
    "email": "alex@example.com", "phone": "+447700900123",
    "linkedin": "https://www.linkedin.com/in/alex-rivera",
    "website": "https://example.com", "location": "London",
    "notice": "1 month", "current_company": "Northwind Ltd",
    "current_title": "Project Manager", "school": "Example University",
    "country_of_residence": "United Kingdom",
}


def _fixture_controls(snap):
    """Snapshot controls re-validated for a fixture: a poisoned snapshot
    cannot smuggle a label or option into the zoo either."""
    if not isinstance(snap, dict) or snap.get("format") != SNAPSHOT_FORMAT:
        raise ValueError("That file is not a live-proof snapshot.")
    if snap.get("version") != SNAPSHOT_VERSION:
        raise ValueError("That snapshot was made by a different version of "
                         "Visaly and cannot be read safely.")
    controls = []
    for index, raw in enumerate(list(snap.get("controls") or [])[:MAX_CONTROLS], 1):
        if not isinstance(raw, dict):
            continue
        label = str(raw.get("label") or "")
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9 /()\-]{0,60}", label) \
                or structure.LEAK.search(label):
            label = f"Question {index}"
        kind = _kind(raw.get("kind"))
        options = [o for o in (raw.get("options") or [])
                   if isinstance(o, str)
                   and re.fullmatch(r"(Option \d+|Yes|No)", o)][:12]
        if not options and kind in ("select", "combobox", "radio", "checkbox"):
            options = ["Option 1", "Option 2"]
        category = raw.get("category") \
            if raw.get("category") in structure.SAFE_CATEGORIES else ""
        controls.append({"label": label, "kind": kind, "category": category,
                         "required": bool(raw.get("required")),
                         "options": options,
                         "disposition": raw.get("disposition")
                         if raw.get("disposition") in DISPOSITIONS else "unknown"})
    # the zoo gate wants at least three controls; pad with fictional
    # standard ones rather than shipping a skeleton that cannot run
    for label, category, kind in (("Full name", "full_name", "text"),
                                  ("Email", "email", "email")):
        if len(controls) >= 3:
            break
        if label not in {c["label"] for c in controls}:
            controls.insert(0, {"label": label, "kind": kind,
                                "category": category, "required": True,
                                "options": [], "disposition": "filled"})
    return controls


def fixture_from_snapshot(snap, fixture_id="live-capture-1"):
    """A form-zoo fixture skeleton (HTML + manifest entry draft) from a
    snapshot. The shapes and dispositions are the live form's; the words
    and answers are fictional. A human still reproduces the exact kit
    behaviour (the TODO in the HTML) before the fixture joins the zoo —
    the skeleton guarantees the structure, privacy and gate shape."""
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", str(fixture_id or "")) \
            or len(str(fixture_id)) > 60:
        raise ValueError("Fixture id must be lowercase words joined by hyphens.")
    controls = _fixture_controls(snap)
    answers, read, parked, calls = {}, {}, {}, []
    for control in controls:
        label, kind = control["label"], control["kind"]
        required = "{required:true}" if control["required"] else "{}"
        if kind == "signature":
            parked[label] = "signature"
            calls.append(f"zooSignature({json.dumps(label)});")
            continue
        if kind == "file":
            answers[label], read[label] = None, "CV"
            calls.append(f"zooUpload({json.dumps(label)},"
                         f"{{dropzone:true{',required:true' if control['required'] else ''}}});")
            continue
        if kind in ("select", "combobox", "radio", "checkbox"):
            answer = "Yes" if "Yes" in control["options"] else control["options"][0]
        elif kind == "switch":
            answer = "Yes"
        elif kind == "slider":
            answer = "8"
        elif kind == "date":
            answer = "2027-02-15"
        elif kind == "number":
            answer = "8"
        elif kind in ("textarea", "richtext"):
            answer = "Happy to relocate."
        else:
            answer = _FICTIONAL.get(control["category"], "Example answer")
        answers[label] = read[label] = answer
        options = json.dumps(control["options"])
        if kind == "select":
            calls.append(f"zooNativeSelect({json.dumps(label)},{options},{required});")
        elif kind == "combobox":
            calls.append(f"zooCombo({json.dumps(label)},{options},{required});")
        elif kind == "radio":
            calls.append(f"zooChoices({json.dumps(label)},{options},"
                         f"{{kind:'radio'{',required:true' if control['required'] else ''}}});")
        elif kind == "checkbox":
            calls.append(f"zooChoices({json.dumps(label)},{options},"
                         f"{{kind:'checks'{',required:true' if control['required'] else ''}}});")
        elif kind == "switch":
            calls.append(f"zooChoices({json.dumps(label)},[],{{kind:'switch'}});")
        elif kind == "slider":
            calls.append(f"zooSlider({json.dumps(label)},{{min:0,max:20}});")
        elif kind == "richtext":
            calls.append(f"zooRich({json.dumps(label)},{required});")
        elif kind == "textarea":
            calls.append(f"zooText({json.dumps(label)},"
                         f"{{textarea:true{',required:true' if control['required'] else ''}}});")
        else:
            input_type = kind if kind in ("email", "tel", "url", "number", "date") else "text"
            calls.append(f"zooText({json.dumps(label)},"
                         f"{{type:{json.dumps(input_type)}"
                         f"{',required:true' if control['required'] else ''}}});")
    expect = {"answers": answers, "read": read}
    if parked:
        expect["parked"] = parked
    failure = snap.get("failure") if snap.get("failure") in FAILURES else ""
    html = (
        f"<!-- Live-capture fixture skeleton (Bit 11): structure from a real "
        f"form, words and answers fictional.\n"
        f"     System: {_safe(snap.get('ats')) or 'unknown'}; failure "
        f"category: {failure or 'none recorded'}.\n"
        f"     TODO before joining the zoo: reproduce the exact kit "
        f"behaviour that failed live\n"
        f"     (async options, masks, portals, conditional reveals) with "
        f"zoo.js builders, and\n"
        f"     confirm every control the live form showed is listed. -->\n"
        f"<title>Live capture</title><h1>Apply: Project Manager</h1>\n"
        f'<script id="expect" type="application/json">\n'
        f"{json.dumps(expect, indent=1)}\n</script>\n"
        f'<form onsubmit="document.title=\'SENT\'; return false" id="form"></form>\n'
        f"<script>\n\n" + "\n".join(calls) + "\nzooSubmit();\n\n</script>\n")
    entry = {
        "id": fixture_id, "kind": "kit",
        "name": f"Live capture ({_safe(snap.get('ats')) or 'unknown'}"
                + (f", {failure}" if failure else "") + ")",
        "file": f"fixtures/{fixture_id}.html",
        "controls": [c["label"] for c in controls],
    }
    if parked:
        entry["parked"] = sorted(parked)
    if structure.LEAK.search(html.replace("alex@example.com", "")
                             .replace("https://www.linkedin.com/in/alex-rivera", "")
                             .replace("https://example.com", "")):
        raise ValueError("The fixture did not pass the privacy check and "
                         "was not made.")
    return {"html": html, "manifest_entry": entry}
