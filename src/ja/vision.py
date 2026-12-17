"""Vision rescue for the leftovers (Muse Visaly Bit 8).

Bits 2-7 leave one honest gap: a control with no semantics at all — a canvas
dropdown, a div-soup yes/no, an icon-only choice, a star rating drawn as
pictures. The ledger accounts for it and parks it, but the worker cannot read
it. This module is the bounded last resort for exactly those parked items:

- it only ever looks at ledger leftovers (parked/uninspectable because Visaly
  could not read them), never at a whole form the worker already handles;
- the picture is a crop around the one control, held in memory, handed only
  to the candidate's own configured writer (or a local vision model if one is
  ever configured), and deleted with the call — never stored, never logged;
- vision only *proposes* what the control is and where its choices sit. It
  never sees the candidate's answer and never invents one: the worker matches
  its own saved answer to a proposed choice, executes the click/type itself,
  and verifies by re-inventorying the step. Unverified means park, never a
  second blind click;
- a verified rescue is learned as a kit fingerprint (structure and relative
  geometry, never words or answers) so the same drawn control is handled
  deterministically next time, with the same guardrails as Bit 4 learning.

Signature pads, robot checks, sign-in/2FA boxes and sensitive questions
(diversity, legal declarations, other-person fields) are never rescued:
they park for the candidate exactly as before.
"""

import hashlib
import re

MAX_RESCUES_PER_STEP = 3
MIN_CONFIDENCE = 0.75
# Bit 17 confidence calibration: actions that type free text or place a
# slider value are harder to undo/verify than a choice click whose result
# the ledger can read back, so they demand more certainty. A dropdown
# opening click (second look) is a click on faith, so it demands most.
CONFIDENCE_FLOOR = {"choice": 0.75, "rating": 0.75, "toggle": 0.8,
                    "dropdown": 0.8, "text": 0.85, "slider": 0.85}
OPENING_CONFIDENCE = 0.88
# Points this close to the crop edge are outside the padded control area:
# a hallucination signature, not a centre of anything drawn.
EDGE_MARGIN = 0.015
# Two distinct choices whose centres are this close cannot be told apart
# by a click; the proposal is ambiguous geometry, so it parks.
MIN_OPTION_SEPARATION = 0.03
KINDS = ("choice", "text", "toggle", "slider", "rating", "dropdown")

# Never looked at, never acted on, whatever vision might say.
NEVER = re.compile(
    r"signature|\bsign (?:here|below)\b|captcha|recaptcha|hcaptcha|turnstile|"
    r"robot|human verification|password|passcode|\bpin\b|\botp\b|one.time|"
    r"verification code|security code|sign.?in|log.?in|two.factor|2fa|"
    r"gender|ethnic|race|disabilit|veteran|sexual orientation|religion|"
    r"criminal|convict|background check|referee|reference.{0,20}(?:name|email|phone)|"
    r"emergency contact|next of kin|"
    # H7: declaration/consent, assessment, payment/bank and date of
    # birth are never vision-rescued or learned, in any wording
    r"declaration|declare|consent|i agree|agree to|certify|acknowledge|"
    r"terms and conditions|privacy (notice|policy)|"
    r"assessment|\btest\b|coding|work sample|case study|exam|quiz|"
    r"payment|card number|credit card|debit card|cvv|bank|sort code|"
    r"iban|account number|date of birth|birth date|\bdob\b",
    re.IGNORECASE)
# Ledger reason codes that mean "could not read it" (ledger.UNACCOUNTED minus
# signature, which is the candidate's alone).
RESCUABLE = {"disagreement", "uninspectable", "unread"}
# Yes is not "I agree" (H7): agreeing is a declaration, a different act
# from answering yes, and the two never match each other.
YES = {"yes", "true", "y", "checked", "on"}
NO = {"no", "false", "n", "unchecked", "off"}
_CONSENT_WORDS = re.compile(
    r"\b(agree|consent|confirm|declare|certify|acknowledge|accept|terms)\b")


def _key(text):
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def never(label):
    return bool(NEVER.search(str(label or "")))


def leftovers(ledger_result, limit=MAX_RESCUES_PER_STEP):
    """The parked items vision may try: unread/uninspectable/disagreement,
    visible geometry known, not a signature, not a never-touch question.
    Required first; bounded so slow vision never blocks the quick fill."""
    entries = (ledger_result or {}).get("entries") or []
    picked = []
    for entry in entries:
        if entry.get("disposition") not in ("parked", "uninspectable"):
            continue
        if entry.get("reason_code") not in RESCUABLE or entry.get("signature"):
            continue
        if entry.get("honeypot") or not entry.get("question", True):
            continue
        if never(entry.get("label")):
            continue
        rect = entry.get("rect") or {}
        if (rect.get("width") or 0) < 8 or (rect.get("height") or 0) < 8:
            continue
        picked.append(entry)
    picked.sort(key=lambda e: (not e.get("required"),))
    return picked[:limit]


def fingerprint(entry):
    """Kit fingerprint of a drawn control: structure + size/aspect buckets,
    never its words. Same kit, same fingerprint, on any host."""
    rect = entry.get("rect") or {}
    width, height = rect.get("width") or 0, rect.get("height") or 0
    aspect = round(width / height, 1) if height else 0
    signature = "|".join([
        str(entry.get("type") or ""), str(entry.get("role") or ""),
        str(entry.get("kit_hint") or ""),
        str(int(width // 40)), str(int(height // 20)), str(aspect),
    ])
    return hashlib.sha256(signature.encode("utf-8")).hexdigest()[:16]


def crop_for(rect, viewport, pad_x=24, pad_top=None, pad_bottom=24):
    """The screenshot crop around one control: the control plus room above
    for its drawn label, clamped to the viewport. None when the control is
    not actually in view (the caller scrolls and re-reads geometry first,
    so coordinates can never be stale from before a scroll/resize)."""
    if not rect or not viewport:
        return None
    vw, vh = viewport.get("width") or 0, viewport.get("height") or 0
    x, y = rect.get("x") or 0, rect.get("y") or 0
    width, height = rect.get("width") or 0, rect.get("height") or 0
    if width < 8 or height < 8 or x + width <= 0 or y + height <= 0 \
            or x >= vw or y >= vh:
        return None
    if pad_top is None:
        # room for the drawn label above, scaled to the control, capped so
        # the crop rarely reaches the previous question's answer (Bit 17)
        pad_top = min(64, max(32, int(height * 0.9)))
    left = max(0, x - pad_x)
    top = max(0, y - pad_top)
    right = min(vw, x + width + pad_x)
    bottom = min(vh, y + height + pad_bottom)
    if right - left < 16 or bottom - top < 16:
        return None
    return {"x": left, "y": top, "width": right - left, "height": bottom - top}


def _point(raw):
    if not isinstance(raw, dict):
        return None
    try:
        x, y = float(raw.get("x")), float(raw.get("y"))
    except (TypeError, ValueError):
        return None
    if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
        return None
    return {"x": x, "y": y}


def _meaningful(text):
    """Label words worth comparing: not a code name, not filler."""
    words = [w for w in _key(text).split()
             if len(w) > 2 and not any(c.isdigit() for c in w)]
    return {w for w in words if w not in ("the", "your", "you", "please")}


def validate_proposal(raw, expected_label=None):
    """A vision proposal, checked strictly. Returns the proposal or None
    (park). Points are relative to the crop (0..1), so display scaling and
    device pixel ratio cannot shift the click. Bit 17 hardening, from the
    vision benchmark's perturbation failures: confidence must be a real
    share and clear a per-kind floor; points must sit inside the padded
    control area, not on the crop edge; distinct choices must be far
    enough apart for a click to tell them apart; rating choices are
    ordered left-to-right (a numeric answer means the nth star); and when
    the page already names the control meaningfully, vision reading a
    wholly different question parks instead of answering the wrong one."""
    if not isinstance(raw, dict):
        return None
    kind = str(raw.get("kind") or "").lower()
    label = " ".join(str(raw.get("label") or "").split())[:200]
    try:
        confidence = float(raw.get("confidence"))
    except (TypeError, ValueError):
        return None
    if kind not in KINDS or not label:
        return None
    if not CONFIDENCE_FLOOR[kind] <= confidence <= 1.0:
        return None
    if never(label):
        return None
    expected = _meaningful(expected_label)
    # one squashed word ("YesNo") is a code name, not a question: only a
    # real multi-word page label can contradict vision's reading
    if len(expected) >= 2 and not expected & _meaningful(label):
        return None
    point = _point(raw.get("point"))
    if point is None or not _inside(point):
        return None
    options = []
    for option in raw.get("options") or []:
        if not isinstance(option, dict):
            continue
        text = " ".join(str(option.get("text") or "").split())[:120]
        at = _point(option.get("point"))
        if text and not never(text):
            if at is None or not _inside(at):
                return None  # a choice vision cannot place parks the lot
            options.append({"text": text, "point": at})
    if kind in ("choice", "rating") and not options:
        return None
    for i, first in enumerate(options):
        for second in options[i + 1:]:
            if _key(first["text"]) == _key(second["text"]):
                continue  # duplicate words park later as ambiguous, honestly
            dx = first["point"]["x"] - second["point"]["x"]
            dy = first["point"]["y"] - second["point"]["y"]
            if (dx * dx + dy * dy) ** 0.5 < MIN_OPTION_SEPARATION:
                return None
    if kind == "rating":
        options.sort(key=lambda o: (round(o["point"]["y"], 1),
                                    o["point"]["x"]))
    return {"kind": kind, "label": label, "confidence": confidence,
            "point": point, "options": options[:24]}


def _inside(point):
    return (EDGE_MARGIN <= point["x"] <= 1 - EDGE_MARGIN
            and EDGE_MARGIN <= point["y"] <= 1 - EDGE_MARGIN)


def opening_allowed(proposal):
    """May the worker click a closed dropdown open for a second look?
    That click is unverifiable until after it lands, so it needs the
    highest confidence of any vision action (Bit 17)."""
    return bool(proposal and proposal.get("kind") == "dropdown"
                and not proposal.get("options")
                and proposal.get("confidence", 0) >= OPENING_CONFIDENCE)


def _matches(option_text, answer):
    want, got = _key(answer), _key(option_text)
    if not want or not got:
        return False
    if want == got:
        return True
    if _CONSENT_WORDS.search(got) or _CONSENT_WORDS.search(want):
        return False  # only the exact words above can agree/consent
    if want in YES or got in YES or want in NO or got in NO:
        # H7: a bare yes/no matches only short yes/no variants ("Yes
        # please"), never a longer sentence that contains it; two
        # different short variants both match, so the caller parks
        # the ambiguity instead of guessing
        short = lambda t: len(t.split()) <= 3
        yesish = lambda t: t in YES or t.split()[0] in YES
        noish = lambda t: t in NO or t.split()[0] in NO
        return short(want) and short(got) and (
            (yesish(want) and yesish(got)) or (noish(want) and noish(got)))
    if want in got.split() or got in want.split():
        return True
    if want in YES and got in YES:
        return True
    return want in NO and got in NO


def plan_execution(proposal, answer):
    """What the worker will do, given its own saved answer. Vision never
    supplies the answer: no saved answer, or no proposed choice matching it,
    means park. Returns {action, point, text?} or None."""
    if not proposal or answer is None or str(answer).strip() == "":
        return None
    answer = str(answer).strip()
    kind = proposal["kind"]
    if kind in ("choice", "rating", "dropdown"):
        # a rating answer may be a number ("4") matching the 4th star even
        # when the stars carry no words vision could read
        hits = [o for o in proposal["options"] if _matches(o["text"], answer)]
        if not hits and kind == "rating" and answer.isdigit():
            index = int(answer) - 1
            if 0 <= index < len(proposal["options"]):
                hits = [proposal["options"][index]]
        if len(hits) != 1:
            return None  # ambiguous or absent: park, never guess
        return {"action": "click", "point": hits[0]["point"],
                "option": hits[0]["text"]}
    if kind == "toggle":
        if _key(answer) not in YES:
            return None  # only switch on for a clear yes; never toggle off blind
        return {"action": "click", "point": proposal["point"]}
    if kind == "slider":
        try:
            value = float(re.sub(r"[^0-9.]", "", answer))
        except ValueError:
            return None
        # the proposal point is the track's left end; options, when vision
        # could read scale labels, bound the value. Without a scale the
        # worker cannot place it honestly.
        scale = []
        for option in proposal["options"]:
            try:
                scale.append((float(re.sub(r"[^0-9.]", "", option["text"])),
                              option["point"]))
            except ValueError:
                continue
        if len(scale) < 2:
            return None
        scale.sort()
        # scale labels must march one way across the track; a jumbled
        # reading would place the value by a broken ruler (Bit 17)
        xs = [point["x"] for _value, point in scale]
        if xs != sorted(xs) and xs != sorted(xs, reverse=True):
            return None
        low, high = scale[0], scale[-1]
        if not low[0] <= value <= high[0] or high[0] == low[0]:
            return None
        share = (value - low[0]) / (high[0] - low[0])
        point = {"x": low[1]["x"] + share * (high[1]["x"] - low[1]["x"]),
                 "y": low[1]["y"] + share * (high[1]["y"] - low[1]["y"])}
        return {"action": "click", "point": point, "value": value,
                "scale": [low[0], high[0]]}
    if kind == "text":
        return {"action": "type", "point": proposal["point"], "text": answer}
    return None


def learned_entry(entry, proposal, execution, crop):
    """The fingerprint record kept after a verified rescue: kind, the
    question's words (to recognise the same question), and the click as a
    share of the control's own box. No answer, no screenshot."""
    if never((proposal or {}).get("label")) or never((entry or {}).get("label")):
        return None
    if not crop or not execution:
        return None
    rect = entry.get("rect") or {}
    point = execution["point"]
    absolute_x = crop["x"] + point["x"] * crop["width"]
    absolute_y = crop["y"] + point["y"] * crop["height"]
    width, height = rect.get("width") or 1, rect.get("height") or 1
    return {
        "fingerprint": fingerprint(entry),
        "kind": proposal["kind"],
        "label": proposal["label"][:200],
        "option": execution.get("option", ""),
        **({"slider_value": execution["value"],
            "slider_scale": execution.get("scale")}
           if proposal["kind"] == "slider"
           and execution.get("value") is not None else {}),
        "rel_x": round((absolute_x - (rect.get("x") or 0)) / width, 4),
        "rel_y": round((absolute_y - (rect.get("y") or 0)) / height, 4),
        "provenance": "vision",
    }


def learned_execution(record, entry, answer):
    """Operate a known drawn kit without vision: same fingerprint, same
    question words, and the saved answer still matches the learned choice.
    Returns an execution in page coordinates, or None."""
    if not record or record.get("fingerprint") != fingerprint(entry):
        return None
    if never(record.get("label")) or never(entry.get("label")):
        return None
    # Identity (H7): the same kit under a different meaningful question
    # is a different control. An uninformative page label ("Yes No", a
    # code name) cannot contradict the learned label; a real one must
    # share its meaningful words with it.
    here = _meaningful(entry.get("label"))
    learned_words = _meaningful(record.get("label"))
    if len(here) >= 2 and learned_words and not here & learned_words:
        return None
    if record.get("kind") == "slider":
        # the learned click places one exact value; another value is a
        # different place on the track and needs vision again
        try:
            want = float(re.sub(r"[^0-9.]", "", str(answer or "")))
            kept = float(record.get("slider_value"))
        except (TypeError, ValueError):
            return None
        if want != kept:
            return None
    if record.get("kind") in ("choice", "rating", "dropdown"):
        if not _matches(record.get("option"), answer):
            return None
    elif (record.get("kind") == "toggle" and _key(answer) not in YES
          or record.get("kind") == "text" and not str(answer or "").strip()
          or record.get("kind") not in KINDS):
        return None
    try:
        rel_x, rel_y = float(record.get("rel_x")), float(record.get("rel_y"))
    except (TypeError, ValueError):
        return None
    if not (0.0 <= rel_x <= 1.0 and 0.0 <= rel_y <= 1.0):
        return None  # a learned click outside its own box is not learned
    rect = entry.get("rect") or {}
    return {
        "action": "type" if record["kind"] == "text" else "click",
        "text": str(answer).strip() if record["kind"] == "text" else "",
        "option": record.get("option", ""),
        "page_point": {
            "x": (rect.get("x") or 0) + rel_x * (rect.get("width") or 0),
            "y": (rect.get("y") or 0) + rel_y * (rect.get("height") or 0),
        },
    }
