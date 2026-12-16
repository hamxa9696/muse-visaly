"""Guided mode + wrong-account detection (Muse Visaly Bit 13).

Two leftovers from earlier bits, handled without weakening any boundary:

1. The unreadable remainder. Closed shadow components, cross-origin frames
   and drawn boxes are accounted and parked (Bit 2), and vision rescue
   (Bit 8) settles some. What remains gets a guided mode: the card names
   the exact box, highlights it in place, the candidate fills it once
   themselves, and Visaly verifies from a fresh ledger that the box is now
   accounted for. Nothing is injected into a cross-origin frame, nothing
   sensitive (payment, bank, password, robot check) is ever guided into,
   and a skip or timeout simply leaves the box parked honestly.

2. Wrong-account detection, privacy-first. Only identity hints the page
   itself shows ("signed in as ...", an account menu naming an email) are
   compared, locally, against the name/email in the candidate's own
   profile. The observed identity is never stored or sent anywhere: the
   result is a flag and plain words. A weak signal (initials, a common
   first name, a company account) only ever asks; it never blocks. No
   signal means no claim. Visaly never signs anyone out and never types
   credentials: the candidate confirms or switches account themselves.

Pure and testable: the browser collects hints/ledger entries, this decides.
"""

import hashlib
import re
import unicodedata

# Boxes guided mode must never walk the candidate into. A payment frame is
# parked plainly with no assist: the candidate deals with it outside the
# application flow, and Visaly never highlights or verifies inside it.
SENSITIVE = re.compile(
    r"card number|credit card|debit card|cvv|cvc|security code|expiry|"
    r"bank account|sort code|routing number|iban|payment|checkout|stripe|adyen|paypal|"
    r"password|passcode|one[- ]time|verification code|captcha|robot|"
    r"social security|national insurance|tax id|passport number",
    re.IGNORECASE)

ASSISTABLE_CODES = {"uninspectable", "unread", "disagreement"}

# Identity-provider pages show the IdP's account chooser, not the portal's
# signed-in account: hints there say nothing about the application account.
SSO_HOSTS = ("accounts.google.com", "login.microsoftonline.com",
             "login.live.com", "appleid.apple.com", "okta.com", "auth0.com",
             "onelogin.com", "id.atlassian.com", "github.com/login")

COMMON_FIRST = {"alex", "sam", "chris", "jordan", "taylor", "jamie", "casey",
                "robin", "pat", "jo", "kim", "lee", "ann", "mary", "john",
                "david", "sarah", "michael", "emma", "james", "anna"}

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def _fold(text):
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9@. ]+", " ", text.lower()).strip()


def sensitive(entry):
    """A box guided mode must not touch: payment/bank/password/robot shapes,
    by label, kit hint or frame source."""
    hay = " ".join(str(entry.get(k) or "") for k in
                   ("label", "kit_hint", "type", "role", "note", "src"))
    return bool(SENSITIVE.search(hay))


def assistable(entry):
    """May guided mode walk the candidate to this parked box? Only the
    unreadable remainder: uninspectable, unread, or a disagreement. Never a
    signature (only they can sign, unguided), never sensitive, never a
    known question that simply has no answer (that is inline answering)."""
    if not isinstance(entry, dict) or sensitive(entry):
        return False
    code = entry.get("reason_code") or ""
    if code == "signature":
        return False
    return code in ASSISTABLE_CODES or bool(entry.get("uninspectable"))


def position_words(entry, viewport=None):
    """Where the box sits, in plain words, from its rect: 'near the top of
    the page', 'on the right side, halfway down'. No coordinates shown."""
    rect = entry.get("rect") or {}
    try:
        x, y = float(rect.get("x") or 0), float(rect.get("y") or 0)
        width = float((viewport or {}).get("width") or 1200)
        height = float((viewport or {}).get("height") or 800)
    except (TypeError, ValueError):
        return "on the page"
    vertical = ("near the top" if y < height * 0.33 else
                "halfway down" if y < height * 0.75 else "further down")
    horizontal = ("on the left" if x < width * 0.33 else
                  "in the middle" if x < width * 0.66 else "on the right")
    return f"{horizontal}, {vertical}"


def instruction(entry, viewport=None, index=0, total=1):
    """The plain instruction for one guided box."""
    label = str(entry.get("label") or "").strip()
    named = f'"{label}"' if label and "another site" not in label \
        and "without a name" not in label else "the highlighted box"
    where = position_words(entry, viewport)
    step = f"Box {index + 1} of {total}: " if total > 1 else ""
    return (f"{step}Visaly cannot read {named} ({where}). "
            "It is outlined on the page: click it and fill it in yourself, "
            "then press \u201cI've filled it\u201d and Visaly will check.")


def queue(parked, viewport=None):
    """The guided queue from ledger parked items: assistable only, required
    first, one at a time, each with its instruction. Sensitive and
    signature boxes stay parked without an assist offer."""
    items = [dict(p) for p in parked or [] if assistable(p)]
    items.sort(key=lambda p: (not p.get("required"), str(p.get("label") or "")))
    for i, item in enumerate(items):
        item["instruction"] = instruction(item, viewport, i, len(items))
        item["fingerprint"] = fingerprint(item)
    return items


def fingerprint(entry):
    """Structure fingerprint of a guided box for Bit 9 learning: shape only
    (type/role/kit/size bucket), hashed. No label, no value, ever."""
    rect = entry.get("rect") or {}
    try:
        w = int(float(rect.get("width") or 0)) // 40
        h = int(float(rect.get("height") or 0)) // 20
    except (TypeError, ValueError):
        w = h = 0
    shape = "|".join([str(entry.get("type") or ""), str(entry.get("role") or ""),
                      str(entry.get("kit_hint") or ""), f"{w}x{h}"])
    return hashlib.sha256(shape.encode("utf-8")).hexdigest()[:16]


def _parked_keys(summary):
    return {(p.get("label") or "", p.get("reason_code") or "")
            for p in (summary or {}).get("parked") or []}


def verify(before, after, target_label, step_advanced=False):
    """Did guided assist work? Compares ledger summaries before/after the
    candidate filled the box themselves.

    Returns {"ok", "outcome", "words"}: ok only when the target box is no
    longer parked unaccounted (filled, or the step advanced past it).
    If a different box changed but the target still parks, that is a
    verification mismatch — the candidate may have filled the wrong box —
    and the target re-parks with plain words. Nothing is assumed."""
    before_keys, after_keys = _parked_keys(before), _parked_keys(after)
    target_still = any(label == target_label and code in ASSISTABLE_CODES
                       for label, code in after_keys)
    if step_advanced and not target_still:
        return {"ok": True, "outcome": "step-advanced",
                "words": "The form moved on, so that box is behind you."}
    if not target_still:
        return {"ok": True, "outcome": "filled-by-candidate-assisted",
                "words": "Checked: that box is accounted for now."}
    changed = before_keys - after_keys
    if changed:
        return {"ok": False, "outcome": "mismatch",
                "words": "That box still looks empty to Visaly — a different "
                         "box changed. Check the highlighted one and try again, "
                         "or skip it and it stays on your list."}
    return {"ok": False, "outcome": "unchanged",
            "words": "That box still looks empty to Visaly. Fill the "
                     "highlighted box, or skip it and it stays on your list."}


# ------------------------------------------------------------- wrong account

def _emails(text):
    return [e.lower() for e in EMAIL.findall(str(text or ""))]


def _name_words(name):
    return [w for w in _fold(name).split() if len(w) > 1]


def assess_account(expected, hints, host="", confirmed_hosts=()):
    """Is this portal signed in as someone else?

    `expected` is {"name", "email"} from the candidate's own profile;
    `hints` are identity strings the page itself shows (account menu,
    "signed in as ..."). Compared locally; the observed identity is never
    returned, stored or sent — only a state and plain words.

    States: "match" (a hint is the candidate), "mismatch" (strong signal:
    a different full email, or a full different name), "weak" (initials, a
    common first name, a company-style account: ask, never block),
    "unknown" (no usable signal: no claim), "confirmed" (the candidate
    already said this host's account is fine — shared/family account).
    SSO identity-provider pages are excluded: their chooser is not the
    portal account."""
    host = str(host or "").lower()
    if host in {str(h).lower() for h in confirmed_hosts or ()}:
        return {"state": "confirmed", "block": False,
                "words": "You confirmed this site's account is fine."}
    if any(host == s or host.endswith("." + s.split("/")[0])
           for s in SSO_HOSTS):
        return {"state": "unknown", "block": False, "words": ""}
    expected = expected or {}
    want_email = str(expected.get("email") or "").lower().strip()
    want_words = _name_words(expected.get("name"))
    hints = [str(h) for h in hints or [] if str(h).strip()][:20]
    if not hints or (not want_email and not want_words):
        return {"state": "unknown", "block": False, "words": ""}

    seen_emails = [e for hint in hints for e in _emails(hint)]
    if want_email and want_email in seen_emails:
        return {"state": "match", "block": False, "words": ""}
    other_emails = [e for e in seen_emails if e != want_email]
    # same person, another address of theirs is plausible (work vs personal):
    # a different email whose local part carries their name is only weak
    strong_email = [e for e in other_emails
                    if not any(w in e.split("@")[0] for w in want_words)]
    if want_email and strong_email:
        return {"state": "mismatch", "block": True,
                "words": "This site looks signed in as someone else. "
                         "Check the account: if it is not yours, sign in with "
                         "your own and Visaly carries on. If it is yours "
                         "(a shared or work account), confirm and Visaly "
                         "will not ask again on this site."}
    if other_emails:
        return {"state": "weak", "block": False,
                "words": "This site shows a different email from your "
                         "profile. If that account is yours, carry on; "
                         "Visaly will not stop you."}

    # name hints: "signed in as Jane Doe", account-menu labels
    for hint in hints:
        # a name only counts in an account context; nav words ("Careers
        # home") are not an identity hint and must not read as a mismatch
        if not re.search(r"signed in|account|profile|welcome|hello|sign out|log ?out",
                         hint, re.I):
            continue
        text = _fold(re.sub(r"signed in as|account|profile|welcome|hello|hi\b",
                            " ", hint, flags=re.I))
        words = [w for w in text.split() if len(w) > 1 and "@" not in w]
        if not words or not want_words:
            continue
        if all(w in words for w in want_words):
            return {"state": "match", "block": False, "words": ""}
        initials = "".join(w[0] for w in want_words)
        if words == [initials] or all(len(w) == 1 for w in words):
            return {"state": "weak", "block": False,
                    "words": "This site shows initials that may be yours. "
                             "Carry on if the account is yours."}
        if len(words) == 1 and words[0] in COMMON_FIRST:
            return {"state": "weak", "block": False,
                    "words": "This site shows a first name that may or may "
                             "not be yours. Carry on if the account is yours."}
        if len(words) >= 2 and not any(w in words for w in want_words):
            # a full name sharing nothing with the candidate's: strong, but
            # company/team accounts exist, so it parks asking, with confirm
            return {"state": "mismatch", "block": True,
                    "words": "This site looks signed in as someone else. "
                             "Check the account: if it is not yours, sign in "
                             "with your own and Visaly carries on. If it is a "
                             "shared or team account you use, confirm and "
                             "Visaly will not ask again on this site."}
    return {"state": "unknown", "block": False, "words": ""}
