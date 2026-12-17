"""Multi-step & conditional forms end-to-end (Muse Visaly Bit 7).

One step at a time was never the hard part; the hard part is that a form is a
small state machine. Answers reveal and hide questions, steps appear and
vanish with a branch, progress indicators lie, validation sends you back to
an earlier step, and the review page can disagree with what was filled.
This module is the pure, testable reading of that machine, shared by the
candidate's browser helper (which reports what it sees) and the automatic
walker (which acts on it):

- **Step graph**: every step seen, in order, with its progress reading, its
  fields' dispositions and the branch answers taken there. Revisiting a step
  with a different branch answer marks the steps after it stale — they were
  filled under the old branch and must be re-checked, never trusted.
- **Progress**: "Step 2 of 5", "2/5", "40%", named stages. A reading that
  contradicts the graph (total shrinks, current goes backwards without a
  Back) is recorded as the page's claim, not believed over the graph.
- **Navigation words**: next / back / save-and-exit / edit / submit told
  apart, so a final step whose button says "Continue" is not mistaken for
  another step, and Submit is never pressed by the helper.
- **Conditional diff**: what an answer revealed, hid, made required, or
  stopped requiring; answers to questions that stopped applying are
  dispositioned, not left stale on the page's behalf.
- **Validation routing**: the page's errors tied back to their fields;
  format errors the worker can safely put right (a date in the shape the
  page asked for, a number without its commas) are fixed once; everything
  else parks with the page's own message in plain words.
- **Review sweep**: the summary step compared with the answers that were
  filled; a mismatch parks before anything is sent.
- **Repeat blocks**: add-another entries counted against the profile, added
  only up to the entries that exist, duplicates refused, removal never
  without the candidate.

No candidate answers are stored in the graph: labels, dispositions, progress
and branch *labels* only (a branch answer is kept as its choice words only
where it is a short yes/no-style choice, never free text).
"""

import hashlib
import re

MAX_GRAPH_STEPS = 40
STEP_SLOW_MS = 20_000  # a step taking longer than this is named slow, once

_PROGRESS = (
    re.compile(r"\bstep\s+(\d{1,2})\s+(?:of|/)\s+(\d{1,2})\b", re.I),
    re.compile(r"\bpage\s+(\d{1,2})\s+(?:of|/)\s+(\d{1,2})\b", re.I),
    re.compile(r"\b(\d{1,2})\s*/\s*(\d{1,2})\b"),
    re.compile(r"\bschritt\s+(\d{1,2})\s+von\s+(\d{1,2})\b", re.I),
    re.compile(r"\b[ée]tape\s+(\d{1,2})\s+sur\s+(\d{1,2})\b", re.I),
    re.compile(r"\bstap\s+(\d{1,2})\s+van\s+(\d{1,2})\b", re.I),
    re.compile(r"\bpaso\s+(\d{1,2})\s+de\s+(\d{1,2})\b", re.I),
)
_PERCENT = re.compile(r"\b(\d{1,3})\s*%\s*(?:complete|completed|done)?\b", re.I)
_REVIEW = re.compile(
    r"\b(review|check|confirm)\b.{0,40}\b(application|answers|details|information|"
    r"submission)\b|\bapplication summary\b|\bsummary of your\b|"
    r"\bplease review\b|\breview and (submit|send)\b", re.I)
_DRAFT = re.compile(
    r"\b(draft (saved|autosaved)|saved as (a )?draft|application saved|"
    r"progress saved|we('ve| have) saved your)\b", re.I)

_NAV = (
    ("submit", re.compile(
        r"^(submit|send)( (my|your|the))?( application| form)?$|"
        r"^(apply( now)?|complete application|finish( and)?( submit| send)?|"
        r"confirm( and (submit|send))?|confirm application|"
        r"bewerbung (absenden|senden)|absenden|"
        r"verzenden|envoyer( ma candidature)?|enviar( solicitud)?|"
        r"invia( candidatura)?)$", re.I)),
    ("save_exit", re.compile(
        r"^(save( and)?( exit| close| finish later| come back later)?|"
        r"save draft|save for later|finish later|come back later|"
        r"speichern und (schlie|beenden)|opslaan en sluiten)$", re.I)),
    ("back", re.compile(
        r"^(back|previous( step| page)?|go back|zur(ü|ue)ck|terug|retour|"
        r"volver|indietro|atr(á|a)s)$", re.I)),
    ("edit", re.compile(r"^(edit|change|update|bearbeiten|wijzigen|modifier|editar)$", re.I)),
    ("next", re.compile(
        r"^(next|continue|proceed|save and continue|save & continue|"
        r"continue application|next step|weiter|volgende|suivant|"
        r"siguiente|avanti|fortfahren)$", re.I)),
)


def _key(label):
    return re.sub(r"[^a-z0-9]+", " ", str(label or "").lower()).strip()


def parse_progress(text):
    """The page's own progress claim: {current, total, percent} or {}.

    "Step 2 of 5" beats a stray "2/5" in body text only by being tried first;
    a percentage alone gives percent without inventing a step count."""
    said = str(text or "")[:4000]
    for pattern in _PROGRESS:
        found = pattern.search(said)
        if found:
            current, total = int(found.group(1)), int(found.group(2))
            if 1 <= current <= total <= 30:
                return {"current": current, "total": total,
                        "percent": round(100 * current / total)}
    found = _PERCENT.search(said)
    if found and 0 <= int(found.group(1)) <= 100:
        return {"percent": int(found.group(1))}
    return {}


_AMBIGUOUS_ADVANCE = re.compile(
    r"^(continue|proceed|continue application|proceed to (apply|submit))$",
    re.I)
_CLEAR_NEXT = re.compile(
    r"^(next|next step|save and continue|save & continue|weiter|"
    r"volgende|suivant|siguiente|avanti|fortfahren)$", re.I)


def clear_multistep(progress=None):
    """Progress that proves another step follows: Step k of n, k<n, or a
    percentage plainly short of complete."""
    progress = progress or {}
    current, total = progress.get("current"), progress.get("total")
    if isinstance(current, int) and isinstance(total, int) \
            and 1 <= current < total:
        return True
    percent = progress.get("percent")
    return isinstance(percent, (int, float)) and 0 < percent < 90 \
        and not (isinstance(current, int) and isinstance(total, int)
                 and current >= total)


def final_step(progress=None, review=False):
    progress = progress or {}
    current, total = progress.get("current"), progress.get("total")
    return bool(review or (isinstance(current, int)
                           and isinstance(total, int)
                           and total >= 1 and current >= total)
                or progress.get("percent") == 100)


def nav_kind(label, progress=None, review=False):
    """What a navigation control does: submit / save_exit / back / edit /
    next / "" (not navigation Visaly will press).

    C2: bare Continue/Proceed/Apply/Send/Confirm are submit-like unless
    clear multi-step progress proves another step follows — on a final
    or unmarked step pressing one may send the application, so it goes
    through the submit safeguards, never the Next path. A clear Next on
    a final/review step is submit-like for the same reason."""
    said = re.sub(r"\s+", " ", str(label or "")).strip().strip("›»→").strip()
    if _AMBIGUOUS_ADVANCE.search(said):
        return "next" if clear_multistep(progress) and not review else "submit"
    if _CLEAR_NEXT.search(said) and final_step(progress, review):
        return "submit"
    for kind, pattern in _NAV:
        if pattern.search(said):
            if kind == "next" and final_step(progress, review):
                return "submit"
            return kind
    return ""


def is_review(text, fields=None):
    """A review/summary step: it says so, and asks little or nothing new."""
    if not _REVIEW.search(str(text or "")[:4000]):
        return False
    questions = [f for f in fields or []
                 if f.get("type") not in ("file", "password", "hidden")]
    return len(questions) <= 3


def draft_saved(text):
    return bool(_DRAFT.search(str(text or "")[:4000]))


def step_id(url, fields, progress=None):
    """A step's identity: its address path and the questions it asks. The
    same step redrawn keeps its identity; a branch that changes the
    questions is a different step, which is exactly what the graph needs."""
    path = re.sub(r"^https?://[^/]+", "", str(url or "")).split("?")[0]
    labels = sorted(_key(f.get("label")) for f in fields or [] if _key(f.get("label")))
    raw = path + "|" + "|".join(labels)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def new_graph():
    return {"steps": [], "transitions": [], "current": None,
            "stale": [], "review": None, "draft_saved": False}


def _branch_words(value):
    """A branch answer worth keeping: short choice words only, never prose."""
    said = re.sub(r"\s+", " ", str(value or "")).strip()
    return said[:40] if said and len(said.split()) <= 4 else ""


def record_step(graph, *, url="", title="", progress=None, fields=None,
                dispositions=None, branches=None, timing_ms=None, review=False):
    """Fold one seen step into the graph. Returns the graph (mutated copy
    semantics: the caller's dict is updated and returned).

    Revisiting a known step updates it in place; if a branch answer there
    changed since last time, every step recorded after it is marked stale:
    those steps were filled under the old branch. A step seen again after
    being stale, and re-accounted, clears its stale mark."""
    graph = graph if isinstance(graph, dict) and "steps" in graph else new_graph()
    fields = fields or []
    identity = step_id(url, fields, progress)
    labels = [str(f.get("label") or "")[:200] for f in fields if f.get("label")]
    branch = {str(k)[:200]: _branch_words(v) for k, v in (branches or {}).items()
              if _branch_words(v)}
    entry = {
        "id": identity,
        "title": str(title or "")[:120],
        "progress": progress or {},
        "fields": labels[:60],
        "dispositions": {str(k)[:200]: str(v)[:40]
                         for k, v in list((dispositions or {}).items())[:60]},
        "branches": branch,
        "review": bool(review),
        "timing_ms": int(timing_ms) if timing_ms else None,
        "slow": bool(timing_ms and timing_ms > STEP_SLOW_MS),
        "visits": 1,
    }
    known = next((s for s in graph["steps"] if s["id"] == identity), None)
    if known is None:
        if len(graph["steps"]) < MAX_GRAPH_STEPS:
            graph["steps"].append(entry)
            known = entry
        else:
            known = entry  # beyond the cap: current only, not stored
    else:
        changed = any(known.get("branches", {}).get(k) not in (None, v)
                      for k, v in branch.items())
        at = graph["steps"].index(known)
        if changed:
            for later in graph["steps"][at + 1:]:
                if later["id"] not in graph["stale"]:
                    graph["stale"].append(later["id"])
        visits = known.get("visits", 1) + 1
        # M3: a revisit with empty/partial dispositions never clears a
        # parked disposition recorded before; only an explicit filled
        # disposition for that label does.
        merged_dispositions = dict(known.get("dispositions") or {})
        for label, disposition in entry["dispositions"].items():
            if disposition == "filled" or label not in merged_dispositions:
                merged_dispositions[label] = disposition
            elif merged_dispositions[label] not in (
                    "parked-required", "unaccounted"):
                merged_dispositions[label] = disposition
        entry["dispositions"] = merged_dispositions
        if not entry["fields"]:
            entry["fields"] = known.get("fields") or []
        known.update(entry)
        known["visits"] = visits
        if identity in graph["stale"]:
            graph["stale"].remove(identity)  # re-seen and re-accounted
    if graph.get("current") and graph["current"] != identity:
        graph["transitions"].append([graph["current"], identity])
        graph["transitions"] = graph["transitions"][-80:]
    graph["current"] = identity
    return graph


def graph_summary(graph):
    """The truthful one-liner for the card/session, or "" when one step is
    all there is (a single-page form needs no step talk)."""
    if not isinstance(graph, dict) or len(graph.get("steps") or []) < 2:
        return ""
    steps = graph["steps"]
    current = next((s for s in steps if s["id"] == graph.get("current")), steps[-1])
    progress = current.get("progress") or {}
    at = steps.index(current) + 1
    total = progress.get("total") or len(steps)
    # the page's claim and the graph can disagree (branching changes the
    # count); say the graph's position and the larger total, never a lie
    total = max(total, len(steps))
    line = f"Step {at} of {total}"
    if current.get("title"):
        line += f" — {current['title']}"
    if graph.get("stale"):
        line += "; earlier answers changed, so later steps need another check"
    if graph.get("draft_saved"):
        line += "; the site saved a draft"
    return line


def graph_verdict(graph):
    """May the whole form be called filled? Every recorded step accounted
    (no required parked disposition), none stale, review (if seen) clean."""
    if not isinstance(graph, dict) or "steps" not in graph:
        return {"filled_ok": True, "reasons": []}
    if not graph.get("steps"):
        return {"filled_ok": False,
                "reasons": ["no step of this form has been checked yet"]}
    reasons = []
    for step in graph["steps"]:
        for label, disposition in (step.get("dispositions") or {}).items():
            if disposition in ("parked-required", "unaccounted"):
                reasons.append(f"{label} still needs you")
    if graph.get("stale"):
        reasons.append("an earlier answer changed: later steps need another check")
    review = graph.get("review") or {}
    if review.get("mismatched"):
        reasons.append("the review page disagrees with what was filled: "
                       + ", ".join(review["mismatched"][:5]))
    return {"filled_ok": not reasons, "reasons": reasons[:10]}


def diff_fields(before, after):
    """What changed between two inventories of a step (an answer was given):
    revealed, hidden, newly required, no longer required, and dependent
    lists whose choices arrived. Labels only, duplicates counted by place."""
    def placed(fields):
        counts, out = {}, {}
        for field in fields or []:
            base = _key(field.get("label"))
            if not base:
                continue
            counts[base] = counts.get(base, 0) + 1
            out[f"{base}#{counts[base]}"] = field
        return out

    was, now = placed(before), placed(after)
    return {
        "revealed": [now[k].get("label") for k in now if k not in was],
        "hidden": [was[k].get("label") for k in was if k not in now],
        "newly_required": [now[k].get("label") for k in now
                           if k in was and now[k].get("required")
                           and not was[k].get("required")],
        "no_longer_required": [was[k].get("label") for k in was
                               if k in now and was[k].get("required")
                               and not now[k].get("required")],
        "options_arrived": [now[k].get("label") for k in now
                            if k in was and (now[k].get("options") or [])
                            and not (was[k].get("options") or [])],
    }


_FORMAT_HINT = re.compile(
    r"format|valid|invalid|must be|enter a|please enter|digits|characters|"
    r"too (long|short)|not recognised|not recognized", re.I)


def fix_value(label, value, message=""):
    """A safe worker fix for a value the page refused on format, or None.

    Only shape changes that cannot change meaning: whitespace, an email's
    case, a number's commas/currency, a date rewritten in the order the
    page named, a postcode's case, a link's missing scheme, a phone's
    separators. Anything that would invent content returns None and parks."""
    said, want = str(value or "").strip(), str(message or "")
    if not said:
        return None
    name = _key(label)
    if "email" in name or "@" in said:
        fixed = said.replace(" ", "").lower()
        return fixed if fixed != said and "@" in fixed else None
    if re.search(r"\b(url|link|website|profile|linkedin|github)\b", name) \
            and "." in said and " " not in said:
        fixed = said if re.match(r"https?://", said) else "https://" + said
        return fixed if fixed != said else None
    date = re.match(r"(\d{4})-(\d{2})-(\d{2})$", said)
    if date and re.search(r"dd|day", want, re.I):
        return f"{date.group(3)}/{date.group(2)}/{date.group(1)}"
    date = re.match(r"(\d{1,2})[/.](\d{1,2})[/.](\d{4})$", said)
    if date and re.search(r"yyyy-mm-dd|iso", want, re.I):
        return f"{date.group(3)}-{int(date.group(2)):02d}-{int(date.group(1)):02d}"
    if re.search(r"\b(salary|pay|amount|number|years|notice|rate)\b", name) \
            or re.search(r"number|digits", want, re.I):
        # M1: "40k" is 40000, never 40: the k is a multiplier, and a
        # grouped/decimal amount keeps its value through the fix.
        from . import values as _values  # noqa: PLC0415

        amount = _values.parse_amount(said)
        if amount is not None and re.search(
                r"\d\s*(k|thousand|m|million)\b|[£$€]|\d[.,]\d{3}\b",
                said, re.IGNORECASE):
            return str(amount) if str(amount) != said else None
        fixed = re.sub(r"[£$€,\s]", "", said)
        fixed = re.sub(r"(?i)(per annum|pa|/year)$", "", fixed)
        if re.fullmatch(r"\d+(\.\d+)?", fixed) and fixed != said:
            return fixed
    if re.search(r"\b(postcode|postal|zip)\b", name):
        fixed = re.sub(r"\s+", " ", said.upper()).strip()
        return fixed if fixed != said else None
    if re.search(r"\b(phone|mobile|telephone)\b", name) \
            and re.search(r"digits|spaces|format", want, re.I):
        fixed = re.sub(r"[\s().-]", "", said)
        return fixed if fixed != said and re.fullmatch(r"\+?\d{7,15}", fixed) else None
    fixed = re.sub(r"\s+", " ", said).strip()
    return fixed if fixed != said else None


def route_validation(errors, fields, known_labels=()):
    """Tie the page's errors to fields. Each error: {label, message}.
    Returns [{label, message, where: this-step|earlier-step|unknown,
    fixable: bool}] — fixable only when the message is about format."""
    here = {_key(f.get("label")) for f in fields or []}
    known = {_key(label) for label in known_labels or ()}
    routed = []
    for error in errors or []:
        label = str(error.get("label") or "")
        message = str(error.get("message") or "")[:300]
        where = ("this-step" if _key(label) in here
                 else "earlier-step" if _key(label) in known else "unknown")
        routed.append({"label": label, "message": message, "where": where,
                       "fixable": bool(_FORMAT_HINT.search(message))})
    return routed


def _same_value(now, want):
    """Strict review comparison (M2): punctuation that carries meaning
    (@ and . in an email, a decimal point) is kept, a phone matches
    only as the same number (national trunk vs dial code aside), and an
    ambiguous shown date never proves the filled one."""
    def fold(s):
        text = re.sub(r"\s+", " ", str(s).strip().lower())
        return re.sub(r"[^0-9a-z@. ]+", "", text).strip(" .")

    if fold(now) and fold(now) == fold(want):
        return True
    # grouped money/numbers: 40,000 == 40000 == £40,000, but 40k != 40
    def amount(s):
        from . import values as _values  # noqa: PLC0415

        return _values.parse_amount(s) if re.search(
            r"[£$€]|\d[.,\s]\d{3}\b|\d\s*(k|thousand|m|million)\b",
            str(s), re.IGNORECASE) else None

    a_amount, b_amount = amount(now), amount(want)
    if a_amount is not None and b_amount is not None:
        return a_amount == b_amount
    digits = lambda s: re.sub(r"\D", "", str(s))  # noqa: E731
    a, b = digits(now), digits(want)
    phone_shaped = lambda s: bool(re.fullmatch(  # noqa: E731
        r"\+?[\d\s().-]{7,}", str(s).strip()))
    if phone_shaped(now) and phone_shaped(want) and len(a) >= 7 and len(b) >= 7:
        if a == b:
            return True
        # national trunk 0 vs dial code: 07700 900123 == +44 7700 900123
        short, long = (a, b) if len(a) < len(b) else (b, a)
        if short.startswith("0") and long.endswith(short[1:]) \
                and 1 <= len(long) - len(short) + 1 <= 3:
            return True
        return False
    iso = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(want))
    shown = re.match(r"(\d{1,2})[/.](\d{1,2})[/.](\d{4})", str(now))
    if iso and shown:
        first, second = int(shown.group(1)), int(shown.group(2))
        year = int(shown.group(3))
        target = (int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))
        if first > 12:  # plainly day first
            return (year, second, first) == target
        if second > 12:  # plainly month first
            return (year, first, second) == target
        return False  # ambiguous order: not proof either way
    return False


def review_check(summary, answers):
    """Compare a review step's {label: shown} with the answers filled.
    Only labels the summary actually shows are judged; a label filled but
    not shown is listed, not failed (summaries abbreviate)."""
    shown = {_key(k): (k, v) for k, v in (summary or {}).items()}
    matched, mismatched, not_shown = [], [], []
    for label, want in (answers or {}).items():
        if not str(want).strip():
            continue
        hit = shown.get(_key(label))
        if hit is None:
            not_shown.append(label)
        elif _same_value(hit[1], want):
            matched.append(label)
        else:
            mismatched.append(label)
    return {"matched": matched, "mismatched": mismatched, "not_shown": not_shown,
            "clean": not mismatched}


def repeat_plan(existing, entries):
    """Add-another arithmetic: how many blocks to add for the profile's
    entries, refusing duplicates and never removing a block. `existing` is
    how many blocks the page shows; entries are dicts with title/company
    (or school/degree). Extra blocks beyond the entries are left alone —
    removal is the candidate's."""
    seen, unique = set(), []
    for entry in entries or []:
        mark = _key(" ".join(str(entry.get(k) or "")
                             for k in ("title", "company", "school", "degree")))
        if mark and mark not in seen:
            seen.add(mark)
            unique.append(entry)
    return {"entries": unique, "add": max(0, len(unique) - int(existing or 0)),
            "fill": min(len(unique), max(int(existing or 0), len(unique))),
            "extra_blocks": max(0, int(existing or 0) - len(unique)),
            "remove": 0}
