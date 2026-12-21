"""Pre-submit trust check (Muse Visaly Bit 18).

One final, candidate-facing check before *they* press Submit anywhere.
Visaly never submits from here; this module only prepares the check:

- every answer listed with where it came from (candidate / rule / learned /
  AI / best-guess / assisted), using the provenance the rest of Visaly
  already records, and saying "source not recorded" honestly where none
  was kept rather than guessing;
- answers changed after the review step was swept are flagged, and a stale
  review blocks the "ready" verdict until the form is re-checked;
- "ready to submit" is gated on the same truth as Bit 10's status model:
  required boxes parked/unaccounted/uninspectable, a stale step, a review
  mismatch, a missing CV the form expects, or unresolved validation all
  block it, in the same plain words;
- a possible duplicate application (same employer and role, exact or
  fuzzy, or the same host's history) is a warning only — the candidate
  decides; nothing is blocked silently, merged or deleted;
- which CV / cover-letter version is attached, with missing or mismatched
  files flagged;
- sensitive answers flagged "check this" without being re-banked, and
  consent/declaration ticks listed as candidate-only: if one appears
  ticked without the candidate's own action, that is flagged prominently
  and blocks "ready";
- a plain markdown summary the candidate keeps, with provenance and
  warnings. It is their own copy, so nothing is scrubbed except that
  passwords and codes are never in it, ever.

Pure and dependency-light, like status.py, so the card, the desk, the
panel and the digest all read the same verdict.
"""

import hashlib
import re
from difflib import SequenceMatcher

from . import steps as steps_mod

PROVENANCE = {
    "candidate": "Your answer",
    "rule": "Visaly's rules, from your profile",
    "learned": "Learned from a form you answered before",
    "inferred": "Worked out from facts you told Visaly — check it",
    "ai": "Written by the AI — check it",
    "best-guess": "AI best guess — check this carefully",
    "assisted": "Filled with your help (guided/vision)",
    "browser-autofill": "Already in the box (your browser's autofill?) — check it",
    "unknown": "Source not recorded — check it",
}

_SOURCE_MAP = {
    "candidate": "candidate", "bank": "candidate", "earlier": "candidate",
    "rules": "rule", "rule": "rule", "profile": "rule",
    "learned": "learned", "structure": "learned", "paraphrase": "learned",
    "inferred": "inferred", "inference": "inferred",
    "model": "ai", "ai": "ai",
    "best-guess": "best-guess", "best_guess": "best-guess", "guessed": "best-guess",
    "assisted": "assisted", "guided": "assisted", "vision": "assisted",
    "browser-autofill": "browser-autofill", "autofill": "browser-autofill",
    "prefilled": "browser-autofill",
}

_DIVERSITY = re.compile(
    r"\bgender\b|\bsex\b|pronoun|ethnic|\brace\b|racial|disab|handicap|"
    r"veteran|armed forces|sexual orientation|\blgbt|religio|belief|"
    r"date of birth|birth date|marital|married|civil status|carer|"
    r"caring responsib", re.I)
_OTHER_PERSON = re.compile(
    r"\b(referee|reference|emergency contact|next of kin|manager|"
    r"supervisor|spouse|partner|parent|guardian)\b.*"
    r"\b(name|email|phone|contact|details)\b|"
    r"\b(name|email|phone) of (your )?(referee|manager|supervisor|"
    r"emergency contact)", re.I)
_SECRET = re.compile(r"password|passcode|one[- ]time code|\botp\b|"
                     r"verification code|security code|\bcvv\b|\bpin\b", re.I)
_DECLARATION = re.compile(
    r"\bi (confirm|declare|agree|consent|certify|understand|acknowledge)\b|"
    r"declaration|consent|privacy (notice|policy)|terms (and|&)|"
    r"i have read|truthful|accurate and complete|gdpr|data protection", re.I)
_WORK_AUTH = re.compile(r"work authori[sz]|authori[sz]ed to work|right to work|eligible to work|"
                        r"sponsor|visa|work permit|citizen", re.I)
_SALARY = re.compile(r"salary|compensation|pay expectation|expected pay|"
                     r"current (pay|salary|earnings)", re.I)
_CONVICTIONS = re.compile(r"convict|criminal|offen[cs]e|felony|misdemean", re.I)


def provenance_of(source, *, best_guess=False, assisted=False):
    """Normalise a recorded source to one provenance. A best guess and an
    assisted fill outrank the plain source: they are what the candidate
    most needs to know. No recorded source stays honestly unknown."""
    if best_guess:
        return "best-guess"
    if assisted:
        return "assisted"
    text = str(source or "").strip().lower()
    if text.startswith(("model", "ai")):
        return "ai"
    return _SOURCE_MAP.get(text, "unknown")


def sensitive_reason(label):
    """Why this answer gets a "check this" flag, or "". Flagging never
    re-banks anything: banking stays the screening module's decision."""
    text = str(label or "")
    if _DIVERSITY.search(text):
        return "a diversity/personal answer"
    if _CONVICTIONS.search(text):
        return "about convictions"
    if _DECLARATION.search(text):
        return "a legal/declaration answer"
    if _WORK_AUTH.search(text):
        return "about work authorisation"
    if _SALARY.search(text):
        return "about salary"
    if _OTHER_PERSON.search(text):
        return "about another person"
    return ""


def is_declaration(label):
    return bool(_DECLARATION.search(str(label or "")))


_CONFIRM_ONLY = {"declaration", "consent", "signature", "assessment",
                 "captcha", "payment", "never_touch", "automation"}
_CONFIRM_ONLY_LABEL = re.compile(
    r"signature|sign here|assessment|aptitude test|coding test|"
    r"password|passcode|\botp\b|verification code|captcha|robot check|"
    r"card number|cvv|bank account|sort code|iban", re.I)
_YESNO = re.compile(
    r"^\s*(are|do|does|did|have|has|will|would|can|could|is|was|were|"
    r"should)\b.*\?\s*$", re.I)
_WHY = {
    "sensitive": "Only you can answer this one.",
    "no_answer": "Visaly has no saved answer yet.",
    "required_empty": "The form needs an answer here.",
    "disagreement": "Visaly could not be sure what this box asks.",
    "unread": "Visaly could not read this box clearly.",
    "uninspectable": "Visaly could not look inside this box.",
    "other_person": "This is about another person.",
    "declaration": "Only you can tick this on the form, if it is true.",
    "consent": "Only you can agree to this on the form, if it is true.",
    "signature": "Only you can sign this on the form.",
    "assessment": "This measures your own ability — only you can do it.",
    "captcha": "Only you can complete the robot check.",
    "payment": "Only you can enter payment details.",
    "never_touch": "Visaly never types this — it is yours alone.",
    "automation": "Only you can answer this on the form.",
}


def _options_of(entry):
    out = []
    for option in (entry.get("options") or []) if isinstance(entry, dict) else []:
        text = str(option.get("text") if isinstance(option, dict)
                   else option or "").strip()
        if text and text.lower() not in ("select", "please select", "choose"):
            out.append(text[:120])
    return list(dict.fromkeys(out))[:30]


def needs_you_items(parked, declarations=()):
    """Parked questions as answerable items, not error lines (Bit 68).

    Each item says how the candidate can answer it right here: yes/no
    buttons, the form's own options, or a typed value. Declarations,
    signatures, assessments and secrets are never answerable here —
    they are one calm line pointing at the form itself. Deduped by
    label, so the same box arriving via parked, declarations and
    answers shows once."""
    declared = {" ".join(str(d.get("label") or "").split()).lower()
                for d in declarations or [] if isinstance(d, dict)}
    items, seen = [], set()
    for entry in parked or []:
        if not isinstance(entry, dict):
            entry = {"label": entry}
        if entry.get("required") is False and \
                entry.get("reason_code") not in _CONFIRM_ONLY | {"sensitive"}:
            continue
        label = " ".join(str(entry.get("label") or "").split()).strip(" *")
        if not label or label.lower() in seen or label.lower() in declared:
            continue  # declarations get their one line below, not a card too
        seen.add(label.lower())
        code = str(entry.get("reason_code") or "")
        options = _options_of(entry)
        confirm_only = (code in _CONFIRM_ONLY or is_declaration(label)
                        or bool(_CONFIRM_ONLY_LABEL.search(label))
                        or label.lower() in declared)
        if confirm_only:
            kind, options = "confirm-only", []
        elif [o.lower() for o in options] in (["yes", "no"], ["no", "yes"]):
            kind, options = "yesno", ["Yes", "No"]
        elif len(options) >= 2:
            kind = "choice"
        elif _YESNO.search(label) or _WORK_AUTH.search(label) \
                or _CONVICTIONS.search(label):
            kind, options = "yesno", ["Yes", "No"]
        elif str(entry.get("type") or "").lower() == "date" or re.search(
                r"\b(date|available from|start date)\b", label, re.I):
            kind = "date"
        elif str(entry.get("type") or "").lower() == "number" or re.search(
                r"how many|years of experience|number of", label, re.I):
            kind = "number"
        else:
            kind = "text"
        items.append({
            "label": label[:300], "kind": kind, "options": options,
            "answerable": kind != "confirm-only",
            "sensitive": sensitive_reason(label),
            "why": _WHY.get(code) or (
                "Only you can do this on the form itself."
                if confirm_only else "Only you know this one."),
        })
    return items


def value_hash(value):
    return hashlib.sha256(" ".join(str(value or "").split())
                          .encode("utf-8")).hexdigest()


def snapshot_hashes(answers):
    """{label: hash} for the review sweep: enough to notice a later edit,
    without keeping a second copy of the answers themselves."""
    return {str(label): value_hash(value)
            for label, value in (answers or {}).items()
            if str(value or "").strip()}


def _norm(text):
    text = re.sub(r"[^a-z0-9 ]+", " ", str(text or "").lower())
    words = [w for w in text.split()
             if w not in ("ltd", "limited", "inc", "llc", "plc", "gmbh",
                          "bv", "b v", "company", "co", "the", "and")]
    return " ".join(words)


def _similar(a, b):
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    tokens_a, tokens_b = set(a.split()), set(b.split())
    jaccard = len(tokens_a & tokens_b) / max(1, len(tokens_a | tokens_b))
    return max(jaccard, SequenceMatcher(None, a, b).ratio())


def duplicate_matches(company, title, host, history, *, app_id=None):
    """Possible duplicates from application history. Warning only.

    Exact: same employer and same role. Fuzzy: same employer and a very
    similar role (or the same role at a very similar employer name).
    Same host with a clearly different role is not a duplicate and raises
    no alarm. Sent/declined/dismissed states are respected in the wording:
    a declined application is one the candidate set aside, not one sent.
    """
    out = []
    for entry in history or []:
        if not isinstance(entry, dict):
            continue
        if app_id is not None and str(entry.get("app_id")) == str(app_id):
            continue
        company_score = _similar(company, entry.get("company"))
        title_score = _similar(title, entry.get("title"))
        same_host = bool(host and entry.get("host")
                         and str(host).lower() == str(entry["host"]).lower())
        if company_score == 1.0 and title_score == 1.0 and _norm(company):
            kind = "exact"
        elif company_score >= 0.85 and title_score >= 0.8:
            kind = "fuzzy"
        elif same_host and title_score >= 0.9 and company_score >= 0.6:
            kind = "fuzzy"
        else:
            continue  # same host, different role: no false alarm
        state = str(entry.get("state") or entry.get("status") or "").lower()
        if state in ("declined", "dismissed", "skipped", "withdrawn"):
            words = ("You set aside an application like this before "
                     f"({entry.get('company') or 'same employer'} — "
                     f"{entry.get('title') or 'same role'}). It was not sent; "
                     "only continue if you mean to apply now.")
            level = "note"
        elif state in ("sent", "submitted", "acknowledged", "interview",
                       "offer", "rejected", "assessment"):
            words = ("You may already have applied for this role "
                     f"({entry.get('company') or 'same employer'} — "
                     f"{entry.get('title') or 'same role'}"
                     f"{', ' + str(entry['at'])[:10] if entry.get('at') else ''}). "
                     "Check before sending another.")
            level = "warning"
        else:
            words = ("Another application like this is already in hand "
                     f"({entry.get('company') or 'same employer'} — "
                     f"{entry.get('title') or 'same role'}). "
                     "You decide which one goes.")
            level = "warning"
        out.append({"kind": kind, "level": level, "words": words,
                    "company": entry.get("company") or "",
                    "title": entry.get("title") or "",
                    "state": state or "in hand", "at": entry.get("at"),
                    "host": entry.get("host") or ""})
    out.sort(key=lambda m: (m["kind"] != "exact", m["level"] != "warning"))
    return out


def _attachment_rows(attachments, expected, needs_cv):
    """Which file version is attached; missing blocks, mismatched warns."""
    rows, blockers, warnings = [], [], []
    attached = {}
    for item in attachments or []:
        if isinstance(item, dict):
            attached[str(item.get("kind") or "").lower()] = item
    wanted = []
    for item in expected or []:
        wanted.append({"kind": str(item).lower()} if isinstance(item, str)
                      else {**item, "kind": str(item.get("kind") or "").lower()})
    if needs_cv and not any(w["kind"] == "cv" for w in wanted):
        wanted.append({"kind": "cv"})
    kinds = [w["kind"] for w in wanted] + \
        [k for k in attached if k not in [w["kind"] for w in wanted]]
    for kind in dict.fromkeys(k for k in kinds if k):
        want = next((w for w in wanted if w["kind"] == kind), {})
        got = attached.get(kind)
        label = "CV" if kind == "cv" else kind.replace("_", " ").title()
        if want and (not got or got.get("attached") is False):
            rows.append({"kind": kind, "label": label, "attached": False,
                         "name": (got or {}).get("name") or "",
                         "version": (got or {}).get("version") or "",
                         "date": (got or {}).get("date") or ""})
            blockers.append(f"attach your {label} yourself: the form expects "
                            "one and none is attached")
            continue
        if not got:
            continue
        row = {"kind": kind, "label": label,
               "attached": got.get("attached", True),
               "name": got.get("name") or "", "version": got.get("version") or "",
               "date": got.get("date") or ""}
        rows.append(row)
        if want.get("name") and got.get("name") and \
                _norm(want["name"]) != _norm(got["name"]):
            warnings.append(f"check the attached {label}: the form has "
                            f"“{got['name']}”, not “{want['name']}”")
        elif want.get("version") and got.get("version") and \
                str(want["version"]) != str(got["version"]):
            warnings.append(f"check the attached {label}: version "
                            f"{got['version']} is attached, not "
                            f"{want['version']}")
    return rows, blockers, warnings


def _changed_since_review(current, snapshot, edits, reviewed_at):
    """Labels whose answer changed after the review sweep. The snapshot
    may carry values or hashes; edits carry timestamps. Either signal
    flags the answer — a stale review must not pass as checked."""
    changed = []
    snap_answers, snap_at = {}, reviewed_at
    if isinstance(snapshot, dict):
        snap_at = snap_at or snapshot.get("at") or snapshot.get("swept_at")
        snap_answers = snapshot.get("hashes") or snapshot.get("answers") or \
            {k: v for k, v in snapshot.items()
             if k not in ("at", "swept_at", "hashes", "answers")}
    for label, was in snap_answers.items():
        now = current.get(label)
        if now is None:
            changed.append(label)  # withdrawn since review
        elif re.fullmatch(r"[0-9a-f]{64}", str(was)):
            if value_hash(now) != was:
                changed.append(label)
        elif " ".join(str(now).split()) != " ".join(str(was).split()):
            changed.append(label)
    for edit in edits or []:
        if not isinstance(edit, dict) or not edit.get("label"):
            continue
        if snap_at and edit.get("at") and str(edit["at"]) > str(snap_at) \
                and edit["label"] not in changed:
            changed.append(edit["label"])
    return changed, bool(snap_answers or snap_at)


def build(*, answers=None, sources=None, best_guesses=(), assisted=(),
          parked=(), ledger=None, steps=None, review_snapshot=None,
          edits=(), reviewed_at=None, attachments=None,
          expected_attachments=None, needs_cv=False, declarations=(),
          validation=(), history=(), company="", title="", host="",
          app_id=None):
    """The trust check. Returns a plain dict every surface renders as-is:
    ready verdict, blockers, warnings, every answer with provenance and
    flags (grouped with true counts), duplicates, attachments,
    declarations, and a fingerprint so a surface announces a change once.
    Never submits anything; the last gate is information."""
    sources = dict(sources or {})
    guessed = {str(x) for x in best_guesses or ()}
    helped = {str(x) for x in assisted or ()}
    if isinstance(answers, dict):
        items_in = [{"label": label, "value": value}
                    for label, value in answers.items()]
    else:
        items_in = [dict(a) for a in answers or [] if isinstance(a, dict)]
    current = {}
    items = []
    for entry in items_in:
        label = str(entry.get("label") or "").strip()
        value = str(entry.get("value") or "")
        if not label or not value.strip():
            continue
        current[label] = value
        provenance = provenance_of(
            entry.get("source") or sources.get(label),
            best_guess=bool(entry.get("best_guess")) or label in guessed,
            assisted=bool(entry.get("assisted")) or label in helped)
        items.append({"label": label, "value": value,
                      "provenance": provenance,
                      "provenance_words": PROVENANCE[provenance],
                      "flags": []})
    changed, had_review = _changed_since_review(
        current, review_snapshot, edits, reviewed_at)
    warnings, blockers = [], []
    for item in items:
        if item["provenance"] == "best-guess":
            item["flags"].append("best-guess")
            warnings.append(f"AI best guess — check this carefully: "
                            f"{item['label']}")
        elif item["provenance"] == "ai":
            item["flags"].append("ai")
        elif item["provenance"] in ("unknown", "browser-autofill"):
            item["flags"].append("check-this")
            if item["provenance"] == "browser-autofill":
                warnings.append("Already in the box before Visaly filled "
                                f"anything, so its source is not recorded — "
                                f"check it: {item['label']}")
        reason = sensitive_reason(item["label"])
        if reason:
            item["flags"].append("check-this")
            item["sensitive"] = reason
            warnings.append(f"Check this ({reason}): {item['label']}")
        if item["label"] in changed:
            item["flags"].append("changed-since-review")
    if changed:
        blockers.append("answers changed since the review page was checked "
                        f"({', '.join(changed[:5])}"
                        f"{' and more' if len(changed) > 5 else ''}): "
                        "look at the review page again before submitting")
    # required parked / unaccounted / uninspectable (Bits 2 + 10 wording).
    # H6: a serious parked reason blocks ready even when the box is
    # optional, and a ledger that says submit_ok false blocks ready
    # whatever filled_ok says.
    serious = {"disagreement", "uninspectable", "signature", "unread",
               "declaration", "consent", "assessment", "sensitive",
               "never_touch", "payment", "captcha", "other_person",
               "automation", "required_empty"}
    declared_labels = {" ".join(str(d.get("label") or "").split()).lower()
                       for d in declarations or [] if isinstance(d, dict)}
    for entry in parked or []:
        if isinstance(entry, dict) and entry.get("required") is False \
                and entry.get("reason_code") not in serious:
            continue
        label = entry.get("label") if isinstance(entry, dict) else entry
        # a declaration named in declarations gets its one line there,
        # not a second "still needs you" error for the same box
        if label and " ".join(str(label).split()).lower() not in declared_labels:
            blockers.append(f"{label} still needs you")
    ledger = ledger or {}
    if ledger and not ledger.get("filled_ok", True):
        names = ledger.get("required_unaccounted") or []
        blockers.append("required boxes still need you"
                        + (f": {', '.join(names[:5])}" if names else ""))
    if ledger and ledger.get("submit_ok") is False:
        names = [str(p.get("label")) for p in ledger.get("parked") or []
                 if isinstance(p, dict) and p.get("label")
                 and p.get("reason_code") in serious]
        blockers.append(
            "Visaly could not account for every box on the form, so it "
            "is not ready to submit"
            + (f": {', '.join(names[:5])}" if names else ""))
    if steps:
        blockers += steps_mod.graph_verdict(steps).get("reasons") or []
    for entry in validation or []:
        if isinstance(entry, dict):
            if entry.get("resolved"):
                continue
            label = entry.get("label") or "a box"
            message = entry.get("message") or "the form shows an error"
            blockers.append(f"{label}: {message}")
        elif str(entry).strip():
            blockers.append(str(entry).strip())
    attach_rows, attach_blockers, attach_warnings = _attachment_rows(
        attachments, expected_attachments, needs_cv)
    blockers += attach_blockers
    warnings += attach_warnings
    declaration_rows = []
    for entry in declarations or []:
        if not isinstance(entry, dict) or not entry.get("label"):
            continue
        ticked = bool(entry.get("ticked"))
        by = str(entry.get("ticked_by") or "").lower()
        row = {"label": str(entry["label"]), "ticked": ticked,
               "candidate_only": True,
               "ticked_by_candidate": ticked and by in ("candidate", "candidate-setting")}
        if not any(d["label"] == row["label"] for d in declaration_rows):
            declaration_rows.append(row)
        if ticked and by not in ("candidate", "candidate-setting"):
            blockers.append(
                f"check this declaration: “{row['label']}” appears ticked, "
                "but Visaly never ticks declarations and has no record of "
                "you ticking it — untick it or confirm it yourself")
        elif not ticked and entry.get("required") is not False:
            blockers.append(f"only you can tick this, if it is true: "
                            f"“{row['label']}”")
    # declarations hiding in the answers list are candidate-only too:
    # one not recorded as the candidate's own blocks "ready" (H6), it is
    # not a warning the candidate can scroll past
    for item in items:
        if is_declaration(item["label"]) and \
                item["provenance"] != "candidate" and \
                not any(d["label"] == item["label"] for d in declaration_rows):
            if "check-this" not in item["flags"]:
                item["flags"].append("check-this")
            blockers.append(
                "check this declaration: "
                f"“{item['label']}” was not recorded as your own answer "
                "— untick it or confirm it yourself before submitting")
    duplicates = duplicate_matches(company, title, host, history,
                                   app_id=app_id)
    warnings += [d["words"] for d in duplicates if d["level"] == "warning"]
    # Dedupe by the box named, not exact wording: the same declaration
    # arrives via parked, declarations and answers, and repeating its
    # full legal text three times is a wall, not a warning. Keep the
    # shortest line per named box; truncate long labels.
    def _short(text):
        text = " ".join(str(text).split())
        return text if len(text) <= 160 else text[:157] + "…"
    def _dedupe(lines):
        seen, out = set(), []
        for line in sorted(lines, key=len):
            m = re.search(r"[“\"](.+?)[”\"]", line)
            key = (" ".join(m.group(1).split()).lower()[:120] if m
                   else " ".join(line.split()).lower()[:120])
            if key in seen: continue
            seen.add(key); out.append(_short(line))
        return out
    blockers = _dedupe(blockers)
    warnings = _dedupe(warnings)
    ready = not blockers
    groups = []
    check_first = [i for i in items if i["flags"]]
    rest = [i for i in items if not i["flags"]]
    if check_first:
        groups.append({"key": "check-first", "label": "Check these first",
                       "count": len(check_first),
                       "collapsed": len(check_first) > 8,
                       "items": check_first})
    by_provenance = {}
    for item in rest:
        by_provenance.setdefault(item["provenance"], []).append(item)
    for provenance in ("candidate", "rule", "inferred", "learned", "assisted", "ai",
                       "best-guess", "browser-autofill", "unknown"):
        rows = by_provenance.get(provenance)
        if rows:
            groups.append({"key": provenance,
                           "label": PROVENANCE[provenance],
                           "count": len(rows), "collapsed": len(rows) > 8,
                           "items": rows})
    headline = ("Ready to submit — after your final check" if ready
                else "Not ready to submit yet")
    detail = ("Everything required is filled and checked. Read it once "
              "more, then press Submit yourself: Visaly never presses it."
              if ready else
              f"{len(blockers)} thing{'s' if len(blockers)!=1 else ''} need you below. Nothing has been sent.")
    fingerprint = hashlib.sha256("|".join(
        [str(ready)] + sorted(blockers) + sorted(warnings)
        + [f"{i['label']}:{i['provenance']}:{','.join(i['flags'])}"
           for i in items]).encode("utf-8")).hexdigest()[:16]
    return {"ready": ready, "headline": headline, "detail": detail,
            "tone": "ok" if ready else "warn",
            "blockers": blockers, "warnings": warnings,
            "items": items, "groups": groups,
            "counts": {"answers": len(items),
                       "check_first": len(check_first),
                       "ai": sum(1 for i in items
                                 if i["provenance"] in ("ai", "best-guess")),
                       "best_guess": sum(1 for i in items
                                         if i["provenance"] == "best-guess"),
                       "changed_since_review": len(changed)},
            "changed_since_review": changed, "had_review": had_review,
            "needs_you": needs_you_items(parked, declarations),
            "duplicates": duplicates, "attachments": attach_rows,
            "declarations": declaration_rows, "fingerprint": fingerprint}


def export_markdown(check, *, company="", title=""):
    """The candidate's own plain summary to keep. Provenance and warnings
    included; passwords and codes never are."""
    lines = ["# Pre-submit check"
             + (f" — {company}" if company else "")
             + (f", {title}" if title else ""), "",
             f"**{check['headline']}.** {check['detail']}", ""]
    if check["blockers"]:
        lines += ["## Still needs you"] + \
            [f"- {b}" for b in check["blockers"]] + [""]
    if check["warnings"]:
        lines += ["## Warnings"] + [f"- {w}" for w in check["warnings"]] + [""]
    if check["duplicates"]:
        lines += ["## Possible duplicate"] + \
            [f"- {d['words']} ({d['kind']} match)" for d in check["duplicates"]] + [""]
    if check["attachments"]:
        lines += ["## Attached files"]
        for row in check["attachments"]:
            bits = [row["label"],
                    "attached" if row["attached"] else
                    "NOT attached" if row["attached"] is False else
                    "written for this application"]
            for key in ("name", "version", "date"):
                if row.get(key):
                    bits.append(str(row[key]))
            lines.append("- " + " · ".join(bits))
        lines.append("")
    if check["declarations"]:
        lines += ["## Declarations (only you can tick these)"]
        for row in check["declarations"]:
            state = ("ticked by you" if row["ticked_by_candidate"]
                     else "ticked — check who ticked it" if row["ticked"]
                     else "not ticked")
            lines.append(f"- {row['label']}: {state}")
        lines.append("")
    lines.append("## Answers")
    for group in check["groups"]:
        lines += ["", f"### {group['label']} ({group['count']})"]
        for item in group["items"]:
            value = ("[never kept in this summary]"
                     if _SECRET.search(item["label"]) else item["value"])
            flags = (f" [{', '.join(item['flags'])}]" if item["flags"] else "")
            lines.append(f"- **{item['label']}**: {value} "
                         f"({item['provenance_words']}){flags}")
    lines += ["", "Visaly never presses Submit. This check is information "
              "only; the decision to send is yours."]
    return "\n".join(lines) + "\n"


def from_record(record, session, *, company="", title="", history=(),
                documents=(), app_id=None):
    """Assemble the check from what Visaly already keeps: the application's
    answers.json record (answers, sources, best-guess labels, inline edits)
    and its fill session (parked, ledger, step graph with the review
    snapshot and observed trust facts). Documents are the CV/letter files
    written for this application, as {name, file, version?, date?}."""
    record = record or {}
    session = session or {}
    graph = session.get("steps") or {}
    facts = graph.get("trust") or {}
    attached_names = {str(a).lower() for a in facts.get("attached") or []}
    attachments, expected = [], []
    for doc in documents or []:
        if not isinstance(doc, dict):
            continue
        name = str(doc.get("name") or doc.get("file") or "")
        kind = ("cv" if re.search(r"\bcv\b|resume", name, re.I)
                else "cover letter" if "letter" in name.lower() else "")
        if not kind:
            continue
        # Only call a document "expected on the form" once a fill has
        # reported what attached; before that its absence proves nothing.
        known = "attached" in facts or "needs_cv" in facts
        if known:
            expected.append({"kind": kind,
                             "name": doc.get("expected_name") or "",
                             "version": doc.get("expected_version") or ""})
        attachments.append({
            "kind": kind, "name": doc.get("attached_name") or name,
            "version": doc.get("version") or "", "date": doc.get("date") or "",
            "attached": (kind in attached_names) if known else None})
    ledger = session.get("ledger") or {}
    check = build(
        answers=record.get("answers") or session.get("answers") or {},
        sources=record.get("sources") or {},
        best_guesses=record.get("best_guesses") or (),
        assisted=ledger.get("assisted_labels") or (),
        parked=session.get("parked") or (),
        ledger=ledger, steps=graph,
        review_snapshot=graph.get("review_snapshot"),
        edits=record.get("trust_edits") or (),
        attachments=attachments, expected_attachments=expected,
        needs_cv=bool(facts.get("needs_cv")),
        declarations=facts.get("declarations") or (),
        validation=facts.get("validation") or (),
        history=history, company=company, title=title,
        host=session.get("host") or "", app_id=app_id)
    if not record and not session and not documents:
        # F1 (bit82): nothing on record can never be "ready" — an
        # empty check is unknown, not filled-and-checked.
        check["ready"] = False
        check["tone"] = "warn"
        check["headline"] = "Not ready to submit yet"
        check["detail"] = ("Visaly has no record of this application, "
                           "so there is nothing checked to submit.")
        check["blockers"] = [
            "Visaly has no record of this application.", *check["blockers"]]
    return check
