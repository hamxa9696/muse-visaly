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
KINDS = ("choice", "text", "toggle", "slider", "rating", "dropdown")

# Never looked at, never acted on, whatever vision might say.
NEVER = re.compile(
    r"signature|\bsign (?:here|below)\b|captcha|recaptcha|hcaptcha|turnstile|"
    r"robot|human verification|password|passcode|\bpin\b|\botp\b|one.time|"
    r"verification code|security code|sign.?in|log.?in|two.factor|2fa|"
    r"gender|ethnic|race|disabilit|veteran|sexual orientation|religion|"
    r"criminal|convict|background check|referee|reference.{0,20}(?:name|email|phone)|"
    r"emergency contact|next of kin",
    re.IGNORECASE)
# Ledger reason codes that mean "could not read it" (ledger.UNACCOUNTED minus
# signature, which is the candidate's alone).
RESCUABLE = {"disagreement", "uninspectable", "unread"}
YES = {"yes", "true", "y", "agree", "i agree", "checked", "on"}
NO = {"no", "false", "n", "disagree", "unchecked", "off"}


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


def crop_for(rect, viewport, pad_x=24, pad_top=64, pad_bottom=24):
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


def validate_proposal(raw):
    """A vision proposal, checked strictly. Returns the proposal or None
    (park). Points are relative to the crop (0..1), so display scaling and
    device pixel ratio cannot shift the click."""
    if not isinstance(raw, dict):
        return None
    kind = str(raw.get("kind") or "").lower()
    label = " ".join(str(raw.get("label") or "").split())[:200]
    try:
        confidence = float(raw.get("confidence"))
    except (TypeError, ValueError):
        return None
    if kind not in KINDS or not label or confidence < MIN_CONFIDENCE:
        return None
    if never(label):
        return None
    point = _point(raw.get("point"))
    if point is None:
        return None
    options = []
    for option in raw.get("options") or []:
        if not isinstance(option, dict):
            continue
        text = " ".join(str(option.get("text") or "").split())[:120]
        at = _point(option.get("point"))
        if text and at and not never(text):
            options.append({"text": text, "point": at})
    if kind in ("choice", "rating") and not options:
        return None
    return {"kind": kind, "label": label, "confidence": confidence,
            "point": point, "options": options[:24]}


def _matches(option_text, answer):
    want, got = _key(answer), _key(option_text)
    if not want or not got:
        return False
    if want == got or want in got.split() or got in want.split():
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
        low, high = scale[0], scale[-1]
        if not low[0] <= value <= high[0] or high[0] == low[0]:
            return None
        share = (value - low[0]) / (high[0] - low[0])
        point = {"x": low[1]["x"] + share * (high[1]["x"] - low[1]["x"]),
                 "y": low[1]["y"] + share * (high[1]["y"] - low[1]["y"])}
        return {"action": "click", "point": point}
    if kind == "text":
        return {"action": "type", "point": proposal["point"], "text": answer}
    return None


def learned_entry(entry, proposal, execution, crop):
    """The fingerprint record kept after a verified rescue: kind, the
    question's words (to recognise the same question), and the click as a
    share of the control's own box. No answer, no screenshot."""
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
    if record.get("kind") in ("choice", "rating", "dropdown"):
        if not _matches(record.get("option"), answer):
            return None
    elif (record.get("kind") == "toggle" and _key(answer) not in YES
          or record.get("kind") == "text" and not str(answer or "").strip()
          or record.get("kind") not in KINDS):
        return None
    rect = entry.get("rect") or {}
    return {
        "action": "type" if record["kind"] == "text" else "click",
        "text": str(answer).strip() if record["kind"] == "text" else "",
        "option": record.get("option", ""),
        "page_point": {
            "x": (rect.get("x") or 0) + record.get("rel_x", 0.5) * (rect.get("width") or 0),
            "y": (rect.get("y") or 0) + record.get("rel_y", 0.5) * (rect.get("height") or 0),
        },
    }
