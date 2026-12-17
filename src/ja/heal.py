"""Self-healing selectors (Muse Visaly Bit 23).

A learned recipe is keyed by a control kit's structure hash. A site redesign
— a wrapper div added, class families renamed, options reordered — changes
that hash, and until now the recipe simply stopped matching and the box went
back to the AI or parked. Healing re-finds the control the recipe was for by
what did not change: its accessible name/label, role and type, the section
it sits in, its neighbouring labels, and its kit family. It heals only on a
confident, unambiguous match; a tie, a weak match, or a sensitive box parks
for the candidate with plain words. A healed recipe is written as a new
version only after the fill read back verified, the previous version is
kept, and a healed version that then fails rolls back to it.

Pure module: the helper mirrors the scoring in fill.js (it must decide
on-page), this is the tested reading and the benchmark.
"""

import re

from .portal import input_key

THRESHOLD = 0.78
MARGIN = 0.08

# Never heal into these, whoever asks: a wrong heal here is not a wrong
# dropdown, it is money, a signature, a declaration or a credential.
NEVER_HEAL = re.compile(
    r"password|passcode|pass code|\bpin\b|\botp\b|one.time|verification code|"
    r"security code|captcha|robot|\bbot\b|sign.?in|log.?in|signature|sign here|"
    r"payment|card number|credit card|cvv|bank|sort code|iban|tax|national insurance|"
    r"declaration|declare|consent|agree|certify|acknowledge|terms and conditions|"
    r"assessment|\btest\b|coding|work sample|case study|"
    r"date of birth|birth date|\bdob\b|"
    r"upload|attach|\bfile\b|resume|\bcv\b", re.IGNORECASE)

PARKED_WORDS = {
    "sensitive": "this box is one Visaly never works out by itself: fill it in yourself",
    "ambiguous": "the site has changed and two boxes now look alike, so Visaly "
                 "could not be sure which one this is: fill it in yourself",
    "weak": "the site has changed and Visaly could not be sure it found the "
            "same box: fill it in yourself",
    "none": "the site has changed and the box Visaly knew is gone: "
            "fill it in yourself",
}


def _tokens(text):
    return {w for w in input_key(str(text or "")).split() if len(w) > 1}


def _label_score(want, got):
    want, got = input_key(want), input_key(got)
    if not want or not got:
        return 0.0
    if want == got:
        return 1.0
    a, b = _tokens(want), _tokens(got)
    if not a or not b:
        return 0.0
    overlap = len(a & b) / len(a | b)
    if want in got or got in want:
        overlap = max(overlap, 0.8)
    return overlap


def _set_score(want, got):
    a = {input_key(x) for x in (want or []) if input_key(x)}
    b = {input_key(x) for x in (got or []) if input_key(x)}
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def descriptor(raw):
    """A control identity kept with a recipe: words that name the question and
    its neighbourhood, never an answer value."""
    raw = raw if isinstance(raw, dict) else {}
    return {
        "label": " ".join(str(raw.get("label") or "").split())[:120],
        "role": re.sub(r"[^a-z]", "", str(raw.get("role") or "").lower())[:20],
        "type": re.sub(r"[^a-z]", "", str(raw.get("type") or "").lower())[:20],
        "kind": re.sub(r"[^a-z]", "", str(raw.get("kind") or "").lower())[:20],
        "section": " ".join(str(raw.get("section") or "").split())[:80],
        "neighbours": [" ".join(str(x).split())[:60]
                       for x in (raw.get("neighbours") or [])[:8] if str(x).strip()],
        "kit_hint": re.sub(r"[^a-z0-9_-]", "", str(raw.get("kit_hint") or "").lower())[:40],
        "required": bool(raw.get("required")),
    }


def sensitive(raw):
    d = descriptor(raw)
    return bool(NEVER_HEAL.search(d["label"]) or d["type"] in ("password", "file", "hidden"))


def score(expected, candidate):
    """0..1: is `candidate` the control `expected` (a recipe's identity) names?
    Role/type incompatibility is a hard zero — a text box never heals into a
    dropdown however alike the labels."""
    e, c = descriptor(expected), descriptor(candidate)
    if e["role"] and c["role"] and e["role"] != c["role"]:
        return 0.0
    if e["type"] and c["type"] and e["type"] != c["type"] and \
            not ({e["type"], c["type"]} <= {"text", "search", "tel", "url", "email"}):
        return 0.0
    if e["kind"] and c["kind"] and e["kind"] != c["kind"]:
        return 0.0
    label = _label_score(e["label"], c["label"])
    if label < 0.5:
        return round(label * 0.5, 4)
    total = 0.55 * label
    total += 0.15 if (e["role"] and e["role"] == c["role"]) or \
        (e["type"] and e["type"] == c["type"]) or (e["kind"] and e["kind"] == c["kind"]) else 0.05
    total += 0.12 * _label_score(e["section"], c["section"]) if e["section"] else 0.06
    total += 0.12 * _set_score(e["neighbours"], c["neighbours"]) if e["neighbours"] else 0.06
    total += 0.06 if e["kit_hint"] and e["kit_hint"] == c["kit_hint"] else 0.0
    return round(min(total, 1.0), 4)


def decide(expected, candidates):
    """Heal or park. Returns {healed, index, confidence, margin, reason,
    words}. Duplicate/ambiguous and sensitive always park."""
    if sensitive(expected):
        return {"healed": False, "index": None, "confidence": 0.0, "margin": 0.0,
                "reason": "sensitive", "words": PARKED_WORDS["sensitive"]}
    scored = []
    for i, candidate in enumerate(candidates or []):
        if sensitive(candidate):
            continue
        scored.append((score(expected, candidate), i))
    scored.sort(reverse=True)
    if not scored or scored[0][0] <= 0:
        return {"healed": False, "index": None, "confidence": 0.0, "margin": 0.0,
                "reason": "none", "words": PARKED_WORDS["none"]}
    best, index = scored[0]
    second = scored[1][0] if len(scored) > 1 else 0.0
    margin = round(best - second, 4)
    if best >= THRESHOLD and margin < MARGIN:
        return {"healed": False, "index": None, "confidence": best, "margin": margin,
                "reason": "ambiguous", "words": PARKED_WORDS["ambiguous"]}
    if best < THRESHOLD:
        return {"healed": False, "index": None, "confidence": best, "margin": margin,
                "reason": "weak", "words": PARKED_WORDS["weak"]}
    return {"healed": True, "index": index, "confidence": best, "margin": margin,
            "reason": "", "words": ""}


def remap_steps(steps, old_nodes, new_nodes):
    """Recipe steps name snapshot indices; a redesign moves nodes. Re-find each
    step's node in the new snapshot by tag/role/type/text/class family/target.
    Returns remapped steps, or None when any step is ambiguous or lost —
    a half-remapped recipe is never run."""
    out = []
    for step in steps or []:
        index = step.get("index")
        if not isinstance(index, int) or not 0 <= index < len(old_nodes or []):
            return None
        old = old_nodes[index]
        scored = []
        for i, node in enumerate(new_nodes or []):
            if node.get("tag") != old.get("tag"):
                continue
            points = 0.0
            if old.get("role") and node.get("role") == old["role"]:
                points += 0.25
            if old.get("type") and node.get("type") == old["type"]:
                points += 0.2
            if old.get("target") and node.get("target"):
                points += 0.35
            if old.get("text") and input_key(node.get("text")) == input_key(old["text"]):
                points += 0.35
            old_cls = {re.sub(r"[0-9].*$", "", str(c).lower()) for c in old.get("cls") or []}
            new_cls = {re.sub(r"[0-9].*$", "", str(c).lower()) for c in node.get("cls") or []}
            if old_cls & new_cls:
                points += 0.15
            scored.append((round(points, 4), i))
        scored.sort(reverse=True)
        if not scored or scored[0][0] < 0.35:
            return None
        if len(scored) > 1 and scored[0][0] - scored[1][0] < 0.1 and \
                not (old.get("target") and new_nodes[scored[0][1]].get("target")):
            return None
        out.append({**step, "index": scored[0][1]})
    return out or None


def verified(expected_answer, read_back, *, state_changed=False):
    """A heal counts only when the page holds exactly the answer read
    back (M11: "Yes" inside "Yes, I agree" is not the answer, and a
    state change beside a mismatched read-back is a wrong heal), or,
    for a drawn choice with nothing readable, its state visibly
    changed. Anything else rolls back."""
    want, got = input_key(expected_answer), input_key(read_back)
    if got:
        return bool(want and want == got)
    return bool(state_changed)


def benchmark(cases):
    """Redesign variants: each case {expected, candidates, answer_index or
    None when it must park}. Repair rate over healable cases, false heals
    (healed onto the wrong box, or healed when it must park) counted apart —
    a false heal is worse than a park."""
    healable = repaired = false_heals = parked_right = 0
    for case in cases or []:
        decision = decide(case["expected"], case["candidates"])
        want = case.get("answer_index")
        if want is None:
            if decision["healed"]:
                false_heals += 1
            else:
                parked_right += 1
        else:
            healable += 1
            if decision["healed"] and decision["index"] == want:
                repaired += 1
            elif decision["healed"]:
                false_heals += 1
    return {"cases": len(cases or []), "healable": healable, "repaired": repaired,
            "repair_rate": round(repaired / healable, 3) if healable else None,
            "false_heals": false_heals, "parked_right": parked_right}
