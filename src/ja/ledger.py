"""Completeness accounting: no field missed silently (Muse Visaly Bit 2).

One inventory of a form can lie by omission: the DOM reader knows the boxes it
was taught, the accessibility tree knows what a screen reader would meet, and
the keyboard knows what Tab actually reaches. A control only one of them sees
is exactly where a missed question hides (a canvas box, a div with a tab
index, an aria-hidden focusable, a closed web component).

So every step is inventoried three independent ways
(plus, in the automatic walker, Chromium's real accessibility tree
via CDP as a fourth witness — Bit 25) and the inventories are
reconciled here into one ledger. Every interactive element ends with a
disposition — filled, parked with a plain reason, honeypot, not-a-question,
or uninspectable with a reason — and a form is only called filled when no
required question is parked, uninspectable or unaccounted for, and no
inventory disagreement was left unparked. Disagreements become parked items
for the candidate, never silent skips.

This module is pure: the browser helper (fill.js) and the automatic walker
(forms.py) collect the inventories, this reconciles them. The same reading
therefore judges both paths, and it is testable without a browser.
"""

import re

SOURCES = ("dom", "a11y", "tab", "cdp")
DISPOSITIONS = ("filled", "parked", "honeypot", "not-a-question", "uninspectable")

# Parked reasons that mean "Visaly could not account for this", as opposed to a
# known question simply left for the candidate (no answer, page refused, ...).
# The automatic walker must not submit over the first kind, even when the
# control looks optional: an unread control may be a consent tick.
UNACCOUNTED = {"disagreement", "uninspectable", "signature", "unread",
               "declaration", "consent", "assessment", "sensitive",
               "never_touch", "payment", "captcha", "other_person",
               "automation", "required_empty"}

# A declaration/consent box that arrives ticked is never "filled" by its
# value alone (H3): only the candidate's own recorded action accounts it.
DECLARATION = re.compile(
    r"\bi (confirm|declare|agree|consent|certify|understand|acknowledge|"
    r"accept)\b|declaration|\bconsent\b|privacy (notice|policy)|"
    r"terms (and|&|of)|i have read|truthful|accurate and complete|"
    r"gdpr|data protection", re.I)

REASONS = {
    "disagreement": "Visaly could see this box one way but not another, so it "
                    "could not be sure what it asks: fill it in yourself",
    "uninspectable": "Visaly cannot look inside this part of the form: "
                     "fill it in yourself",
    "signature": "this asks for a signature: only you can sign it",
    "unread": "Visaly could not read this box — it needs your eyes: "
              "fill it in yourself",
    "disabled": "this box is switched off on the page: check it yourself",
    "required_empty": "this required box is still empty",
}


def _key(label):
    return re.sub(r"[^a-z0-9]+", " ", str(label or "").lower()).strip()


_TEXT_KINDS = {"text", "email", "tel", "url", "search", "number",
               "password", "date", "month", "week", "time",
               "datetime-local", "textarea", "textbox", "searchbox",
               "spinbutton"}
_CHOICE_KINDS = {"select", "select-one", "select-multiple", "combobox",
                 "listbox"}


def _kind(entry):
    """Witnesses name the same control differently (dom type=email,
    a11y role=textbox): those are one question, not duplicates (H4)."""
    kind = str(entry.get("type") or entry.get("role") or "").lower()
    if kind in _TEXT_KINDS:
        return "text"
    if kind in _CHOICE_KINDS:
        return "choice"
    return kind


def _identity(entry, occurrence):
    """How the same control is recognised across inventories: a stable id the
    collector gave the element, else its group, else label+kind+occurrence
    (duplicate labels stay separate questions, in order)."""
    if entry.get("group"):
        return "group:" + str(entry["group"])
    if entry.get("id") not in (None, ""):
        return "id:" + str(entry["id"])
    base = f"{_kind(entry)}:{_key(entry.get('label'))}"
    return f"{base}#{occurrence.get(base, 0)}"


def reconcile(inventories, outcomes=None):
    """Reconcile {source: [entry, ...]} into one ledger.

    An entry is a dict the collector made: id/group, label, type/role,
    required, question (False for buttons/links/navigation), and any of
    honeypot, uninspectable (reason), signature, disabled, readonly,
    value_present, filled, parked_reason, not_question_reason.
    `outcomes` optionally maps label -> "filled" or a parked reason, for a
    caller that knows outcomes by label rather than by element.

    Returns {entries, counts, parked, disagreements, required_unaccounted,
    complete, filled_ok, submit_ok, summary}. `complete` means every element
    has a disposition; `filled_ok` means the form may be called filled;
    `submit_ok` means nothing unaccounted stands in the way of sending.
    """
    outcomes = outcomes or {}
    merged = {}
    order = []
    for source in SOURCES:
        occurrence = {}
        for raw in (inventories or {}).get(source) or []:
            if not isinstance(raw, dict):
                continue
            entry = dict(raw)
            base = f"{_kind(entry)}:{_key(entry.get('label'))}"
            occurrence[base] = occurrence.get(base, 0) + 1
            identity = _identity(entry, occurrence)
            held = merged.get(identity)
            if held is None:
                held = merged[identity] = {
                    "identity": identity, "label": "", "type": "", "role": "",
                    "required": False, "question": True, "sources": [],
                    "members": 0, "honeypot": False, "uninspectable": "",
                    "signature": False, "disabled": False, "readonly": False,
                    "value_present": False, "filled": False, "assisted": False,
                    "verified": False,
            "parked_reason": "",
                    "not_question_reason": "", "note": "", "expected": [],
                    "rect": None, "kit_hint": "",
                }
                order.append(identity)
            held["sources"] = sorted(set(held["sources"]) | {source})
            held["members"] += 1
            # the fullest label any inventory gives it; a group keeps its
            # question (a phone composite is the number's question, never
            # its country-code menu's)
            label = str(entry.get("label") or "").strip()
            calling = re.search(r"country code|calling code", label, re.I)
            held_calling = re.search(r"country code|calling code",
                                     held["label"], re.I)
            if label and not calling and (held_calling or not held["label"] or
                                          (not identity.startswith("group:") and
                                           len(label) > len(held["label"]))):
                held["label"] = label[:300]
            elif label and not held["label"]:
                held["label"] = label[:300]
            held["type"] = held["type"] or str(entry.get("type") or "")
            held["role"] = held["role"] or str(entry.get("role") or "")
            held["required"] = held["required"] or bool(entry.get("required"))
            if entry.get("question") is False:
                held["question"] = False
            for flag in ("honeypot", "signature", "disabled", "readonly",
                         "value_present", "filled"):
                held[flag] = held[flag] or bool(entry.get(flag))
            if entry.get("expected"):
                held["expected"] = sorted(set(held["expected"]) | set(entry["expected"]))
            if isinstance(entry.get("rect"), dict) and not held["rect"]:
                held["rect"] = {k: entry["rect"].get(k)
                                for k in ("x", "y", "width", "height")}
            if entry.get("kit_hint") and not held["kit_hint"]:
                held["kit_hint"] = str(entry["kit_hint"])[:80]
            for text in ("uninspectable", "parked_reason", "not_question_reason", "note"):
                if entry.get(text) and not held[text]:
                    held[text] = str(entry[text])[:300]

    entries = []
    label_counts = {}
    for identity in order:
        label_counts[_key(merged[identity]["label"])] = \
            label_counts.get(_key(merged[identity]["label"]), 0) + 1
    label_seen = {}
    for identity in order:
        held = merged[identity]
        key = _key(held["label"])
        label_seen[key] = label_seen.get(key, 0) + 1
        occurrence = label_seen[key]
        # H4: a label-keyed outcome accounts a duplicate only with an
        # explicit index ("Email#2"), an identity key, or a list whose
        # count matches the duplicates exactly. A bare label outcome for
        # one of several identical labels accounts none of them: which
        # one it meant is a guess, and value_present must prove the rest.
        outcome = outcomes.get(identity) or outcomes.get(
            f"{held['label']}#{occurrence}") or outcomes.get(
            f"{key}#{occurrence}")
        if outcome is None:
            raw = outcomes.get(held["label"], outcomes.get(key))
            if isinstance(raw, (list, tuple)):
                if len(raw) == label_counts.get(key, 0):
                    outcome = raw[occurrence - 1]
            elif label_counts.get(key, 0) <= 1:
                outcome = raw
        if outcome == "assisted":
            # the candidate filled this unreadable box themselves in guided
            # mode (Bit 13) and a fresh ledger verified it: filled, and
            # marked assisted so no surface claims Visaly read it
            held["filled"] = True
            held["assisted"] = True
        elif outcome == "verified":
            # the worker operated a drawn control and read the page state
            # change back (Bit 8 vision rescue): that is proof, not a label
            held["filled"] = True
            held["verified"] = True
        elif outcome == "filled" and (held["type"] in ("file", "listbox", "combobox",
                                                     "radio", "checkbox", "dateparts")
                                    or held["role"] in ("combobox", "listbox", "radio",
                                                        "checkbox", "switch")):
            # a label alone never proves a typing box still holds its answer:
            # value_present, read back from the page, does that
            held["filled"] = True
        elif outcome and outcome != "filled" and not held["parked_reason"]:
            # a typing box's "filled" outcome is proved by value_present
            # read back from the page, never by parking it as a reason
            held["parked_reason"] = str(outcome)[:300]
        held["disposition"], held["reason"], held["reason_code"] = _disposition(
            held, {s for s in SOURCES if s in (inventories or {})})
        entries.append(held)

    counts = {name: 0 for name in DISPOSITIONS}
    for entry in entries:
        counts[entry["disposition"]] += 1
    # actionable parked items: an optional known question with no answer is
    # dispositioned in the ledger but is not work for the candidate
    from . import guided as _guided  # local: guided reads ledger shapes

    parked = [{"label": e["label"] or "a field without a name", "reason": e["reason"],
               "reason_code": e["reason_code"], "required": e["required"],
               "sources": e["sources"], "identity": e["identity"],
               "type": e["type"], "role": e["role"], "rect": e["rect"],
               "kit_hint": e["kit_hint"],
               "assistable": _guided.assistable(
                   {"label": e["label"], "reason_code": e["reason_code"],
                    "kit_hint": e["kit_hint"], "type": e["type"],
                    "role": e["role"]})}
              for e in entries if e["disposition"] in ("parked", "uninspectable")
              and not (e["reason_code"] == "no_answer" and not e["required"])]
    disagreements = [e for e in entries if e["reason_code"] == "disagreement"]
    required_unaccounted = [p for p in parked if p["required"]]
    filled_ok = not required_unaccounted and not any(
        e["disposition"] == "uninspectable" and e["required"] for e in entries)
    submit_ok = filled_ok and not any(p["reason_code"] in UNACCOUNTED for p in parked)
    summary = {
        "witnesses": [s for s in SOURCES if s in (inventories or {})],
        "counts": counts,
        "questions": sum(1 for e in entries if e["question"]),
        "disagreements": len(disagreements),
        "required_unaccounted": [p["label"] for p in required_unaccounted][:20],
        "parked": parked[:20],
        "assisted": sum(1 for e in entries if e.get("assisted")),
        "assisted_labels": [e["label"] for e in entries if e.get("assisted")][:20],
        "complete": all(e["disposition"] in DISPOSITIONS for e in entries),
        "filled_ok": filled_ok,
        "submit_ok": submit_ok,
    }
    return {"entries": entries, "counts": counts, "parked": parked,
            "disagreements": disagreements,
            "required_unaccounted": required_unaccounted,
            "complete": summary["complete"], "filled_ok": filled_ok,
            "submit_ok": submit_ok, "summary": summary}


def _disposition(e, present=None):
    """(disposition, plain reason, reason code) for one merged entry."""
    if e["honeypot"]:
        return "honeypot", "a trap box for programs: never filled", "honeypot"
    if e["signature"]:
        return "parked", REASONS["signature"], "signature"
    if not e["question"]:
        return "not-a-question", e["not_question_reason"] or "not a question", "not_a_question"
    # H3: a value sitting in the box never overrides uninspectable,
    # parked or declaration. Only the candidate's own guided fill
    # (assisted) or a verified rescue accounts those.
    proven = e.get("assisted") or e.get("verified")
    if DECLARATION.search(e.get("label") or "") and not proven \
            and not e["filled"]:  # a mere value_present never accounts it
        return ("parked",
                "a declaration or consent: only you can tick this, if it "
                "is true", "declaration")
    if e["uninspectable"] and not proven:
        return "uninspectable", e["uninspectable"], "uninspectable"
    if e["parked_reason"] and not proven:
        return "parked", e["parked_reason"], _reason_code(e["parked_reason"])
    if e["filled"] or e["value_present"]:
        return "filled", "", ""
    if (e["disabled"] or e["readonly"]) and not e["required"]:
        return "not-a-question", "switched off or read-only on the page", "disabled"
    if e["disabled"] or e["readonly"]:
        return "parked", REASONS["disabled"], "disabled"
    # A question no outcome accounted for. If every inventory saw it, it is a
    # known question left empty; if only some saw it, that disagreement is
    # itself the thing to park — never a silent skip.
    expected = set(e["expected"]) or set(present or SOURCES)
    # a witness beyond the expected set (CDP, Bit 25) agreeing is proof,
    # not disagreement; a missing expected witness is the disagreement
    if not expected.issubset(set(e["sources"])):
        return "parked", REASONS["disagreement"], "disagreement"
    if e["required"]:
        return "parked", REASONS["required_empty"], "required_empty"
    return "parked", "Visaly has no saved answer for it yet", "no_answer"


def _reason_code(reason):
    """Serious parked reasons get blocking codes (H5), mirrored in
    fill.js / forms.LEDGER_JS: an optional declaration, assessment,
    code box or unread control still blocks submit."""
    text = str(reason or "").lower()
    if re.search(r"password|passcode|\botp\b|verification code|"
                 r"security code|one[- ]time|never types|never handles", text):
        return "never_touch"
    if re.search(r"captcha|robot check|human verification", text):
        return "captcha"
    if re.search(r"assessment|measures your own ability|take the test", text):
        return "assessment"
    if re.search(r"declaration|consent|never agrees|never declares|"
                 r"only you can tick", text):
        return "declaration"
    if re.search(r"bank|payment|card number|cvv|sort code|iban", text):
        return "payment"
    if "another person" in text or "their details" in text:
        return "other_person"
    if re.search(r"who is filling|human or|automation question", text):
        return "automation"
    if re.search(r"sensitive|diversity|personal question|identity or "
                 r"right-to-work", text):
        return "sensitive"
    if "could not read" in text or "cannot read" in text \
            or "needs your eyes" in text or "hidden on the page" in text:
        return "unread"
    if "signature" in text or "sign it" in text or "only you can sign" in text:
        return "signature"
    if "cannot look inside" in text or "could not look inside" in text:
        return "uninspectable"
    if "one way but not another" in text:
        return "disagreement"
    if "required box is still empty" in text:
        return "required_empty"
    return "left"


def summary_line(summary):
    """One plain line for the card/digest, or "" when there is nothing to say."""
    if not summary:
        return ""
    counts = summary.get("counts") or {}
    parts = []
    if counts.get("filled"):
        parts.append(f"{counts['filled']} filled")
    actionable = len(summary.get("parked") or [])
    if actionable:
        parts.append(f"{actionable} left for you")
    if counts.get("uninspectable"):
        parts.append(f"{counts['uninspectable']} Visaly could not look inside")
    if counts.get("honeypot"):
        parts.append(f"{counts['honeypot']} trap box(es) ignored")
    return "Checked every box on the form: " + ", ".join(parts) + "." if parts else ""
