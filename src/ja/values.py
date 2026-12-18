"""Value formatting for forms (Bit 4): phone, dates, salary, country names.

Self-contained on purpose: libphonenumber/Babel would add dependency and
data weight for the handful of formats job forms actually demand, and the
candidate's own number/date is already known-good — this only reshapes it
for the box in front of it, never invents digits.
"""

import math
import re
import unicodedata
from datetime import date

DIAL = {"GB": "44", "IE": "353", "DE": "49", "FR": "33", "ES": "34", "NL": "31",
        "IT": "39", "CH": "41", "US": "1", "CA": "1", "AU": "61", "PK": "92",
        "IN": "91", "AE": "971", "SA": "966", "QA": "974", "KW": "965",
        "OM": "968", "BH": "973", "SE": "46", "NO": "47", "DK": "45",
        "FI": "358", "PT": "351", "LU": "352", "PL": "48"}
COUNTRY_GROUPS = [
    {"uk", "united kingdom", "great britain", "gb", "britain"},
    {"us", "usa", "united states", "united states of america", "america"},
    {"uae", "united arab emirates", "emirates"},
    {"netherlands", "holland", "the netherlands", "nl"},
    {"germany", "deutschland", "de"},
    {"france", "fr"},
    {"spain", "espana", "es"},
    {"italy", "italia", "it"},
    {"switzerland", "schweiz", "suisse", "svizzera", "ch"},
    {"austria", "osterreich", "at"},
    {"poland", "polska", "pl"},
    {"sweden", "sverige", "se"},
    {"norway", "norge", "no"},
    {"denmark", "danmark", "dk"},
    {"finland", "suomi", "fi"},
    {"portugal", "pt"},
    {"belgium", "belgie", "belgique", "be"},
    {"ireland", "eire", "ie"},
    {"pakistan", "pk"},
    {"india", "in"},
    {"canada", "ca"},
]


# Letters NFKD does not decompose: without these Ł/Ø/Æ/Œ/Đ/Þ/Ð vanish
# (or split the word), so "España"/"Łódź" never match their plain forms.
TRANSLITERATE = str.maketrans({
    "ł": "l", "ø": "o", "æ": "ae", "œ": "oe", "đ": "d", "ð": "d",
    "þ": "th", "ß": "ss", "ı": "i", "ŋ": "n", "ħ": "h", "ŧ": "t",
})


def _fold(value):
    text = str(value or "").casefold().translate(TRANSLITERATE)
    text = "".join(c for c in unicodedata.normalize("NFKD", text)
                   if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def _country_fold(value):
    """A country option without its dial code: "Pakistan (+92)" -> "pakistan",
    "United Kingdom of Great Britain and Northern Ireland" -> "united kingdom"."""
    text = _fold(re.sub(r"\+\s*\d{1,4}\b", " ", str(value or "")))
    text = re.sub(r"\b\d+\b", " ", text)
    text = " ".join(text.split())
    if text.startswith("united kingdom"):
        return "united kingdom"
    if text.startswith("united states"):
        return "united states"
    return text


def country_option(options, wanted):
    """The form's own wording for a country, via synonym groups; else None.
    Duplicate matching options park (None), as do ambiguous names."""
    target = _country_fold(wanted)
    if not target:
        return None
    group = next((g for g in COUNTRY_GROUPS if target in g), {target})
    if target in ("england", "scotland", "wales", "northern ireland"):
        # A constituent country may take the sovereign option ("England"
        # -> "United Kingdom"), never the reverse: "UK" must not pick
        # "England" for a candidate who may be Scottish or Welsh.
        uk = COUNTRY_GROUPS[0]
        hits = [o for o in options or []
                if _country_fold(o) == target or _country_fold(o) in uk]
    else:
        hits = [o for o in options or [] if _country_fold(o) in group]
    return hits[0] if len(hits) == 1 else None


def dial_code(value, *, country=None):
    """The known dial code a number starts with, or None. The job's
    country wins when it fits; otherwise the longest known code that
    leaves a plausible national number. Never a greedy 3-digit guess:
    +92 300… is 92, not 923."""
    raw = str(value or "").strip()
    digits = re.sub(r"\D", "", raw.split("x")[0].split("ext")[0])
    if digits.startswith("00"):
        digits = digits[2:]
    elif not raw.startswith("+"):
        return DIAL.get(str(country or "").upper())
    known = sorted(set(DIAL.values()), key=len, reverse=True)
    own = DIAL.get(str(country or "").upper())
    if own and digits.startswith(own) and len(digits) > len(own) + 5:
        return own
    for code in known:
        if digits.startswith(code) and len(digits) > len(code) + 5:
            return code
    return None


# Plausible national-number lengths (digits after the dial code, trunk 0
# removed; Italy keeps its 0). A shape outside these is returned untouched
# rather than dressed up as a valid number.
NATIONAL_LENGTHS = {
    "44": (10, 10), "353": (9, 9), "49": (10, 11), "33": (9, 9),
    "34": (9, 9), "31": (9, 9), "39": (9, 10), "41": (9, 9),
    "1": (10, 10), "61": (9, 9), "92": (10, 10), "91": (10, 10),
    "971": (9, 9), "966": (9, 9), "974": (8, 8), "965": (8, 8),
    "968": (8, 8), "973": (8, 8), "46": (7, 9), "47": (8, 8),
    "45": (8, 8), "358": (6, 10), "351": (9, 9), "352": (6, 9),
    "48": (9, 9),
}


def format_phone(value, *, country=None, national_only=False):
    """+44 7700 900123 shaped for the box; national_only drops the dial code.

    Unknown or implausible shapes are returned untouched — never guess
    digits. An extension is never folded into the number, and a trunk 0
    after the dial code ("+44 07700…", "+1 0212…") is dropped, not kept
    as part of the number. Italy is the exception: its leading 0 is part
    of the number, so a national Italian number keeps exactly one 0.
    """
    raw = str(value or "").strip()
    if re.search(r"\b(ext|extension|x)\s*\d+\s*$", raw, re.IGNORECASE):
        return raw  # an extension is a different box; do not merge digits
    digits = re.sub(r"\D", "", raw)
    if len(digits) < 7 or len(digits) > 15:
        return raw or None
    code = DIAL.get(str(country or "").upper())
    international = raw.startswith("+") or digits.startswith("00")
    if digits.startswith("00"):
        digits = digits[2:]
        international = True
    if not international and code and digits.startswith("0"):
        digits = code + digits[1:]
        international = True
    if not international and code and digits.startswith(code) \
            and len(digits) > len(code) + 5:
        international = True  # dial code written without + or 00
    if international:
        known = dial_code("+" + digits, country=country)
        if known:
            rest = digits[len(known):]
            if rest.startswith("0") and known != "39":  # trunk 0 (not Italy)
                rest = rest[1:]
            low, high = NATIONAL_LENGTHS.get(known, (6, 12))
            if not low <= len(rest) <= high:
                return raw  # implausible length: do not invent validity
            if national_only and (not code or known == code):
                if known == "1":
                    return rest
                # Italy's rest already carries its 0; others gain the trunk.
                return rest if rest.startswith("0") else "0" + rest
            grouped = rest[:4] + (" " + rest[4:] if len(rest) > 4 else "")
            return f"+{known} {grouped}"
        return raw  # unknown dial code: untouched, not a guessed split
    if national_only:
        return raw
    return raw

MAX_AMOUNT = 100_000_000
_CURRENCY_WORD = r"(?:gbp|eur|usd|cad|chf|sek|dkk|nok|aed|sar|qar|pkr|inr|aud)"
_AMOUNT_RE = re.compile(
    r"^(?:[£€$]|" + _CURRENCY_WORD + r")?\s*"
    r"(?P<number>\d[\d\s.,]*|\.\d+)"
    r"\s*(?P<mult>k|thousand|m|million)?"
    r"(?:\s*(?:[£€$]|" + _CURRENCY_WORD + r"))?"
    r"(?:\s*(?:per\s+(?:annum|year)|p\.?a\.?|/\s*year|annually|yearly))?$")


def parse_amount(value):
    """'£40,000', '40k', '40.000 €', '40,000.00', '1.2m' -> int or None.

    The whole string must be the amount (currency and a per-year tail
    aside): a range ("40 to 50k"), a negative, scientific notation
    ("1e6"), a glued suffix ("40k5"), an over-precise tail
    ("£40,000.999") or anything over 100M is None, never a guessed or
    invented figure: a wrong salary is worse than a parked box."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if not math.isfinite(value) or not 0 < value <= MAX_AMOUNT:
            return None
        return int(round(value)) or None
    text = str(value or "").casefold().replace("\u00a0", " ").strip()
    if not text or len(text) > 40:
        return None
    match = _AMOUNT_RE.match(text)
    if not match:
        return None
    number = match.group("number").strip()
    multiplier = {"k": 1000, "thousand": 1000,
                  "m": 1_000_000, "million": 1_000_000}.get(
                      match.group("mult") or "", 1)
    if number.startswith("."):  # ".5k" is 500, never 5000
        if not multiplier > 1:
            return None
        amount = round(float(number) * multiplier)
        return amount if 0 < amount <= MAX_AMOUNT else None
    number = number.rstrip(".,")
    if not number or number.endswith((" ",)):
        return None
    # Both separators present: the last one is the decimal point and must
    # carry 1-2 digits. "40,000.999" mixes grouping styles and is
    # ambiguous (40,000.999 vs 40,000,999) — park it, never invent.
    if "." in number and "," in number and not re.fullmatch(
            r"\d{1,3}(?:,\d{3})+\.\d{1,2}|\d{1,3}(?:\.\d{3})+,\d{1,2}",
            number):
        return None
    # grouped thousands with a decimal tail: 40,000.00 / 40.000,50
    grouped = re.fullmatch(r"(\d{1,3}(?:[.,\s]\d{3})+)(?:[.,](\d{1,2}))?",
                           number)
    if grouped:
        amount = int(re.sub(r"\D", "", grouped.group(1))) * multiplier
        return amount if 0 < amount <= MAX_AMOUNT else None
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+", number):
        amount = int(re.sub(r"[.,]", "", number)) * multiplier
        return amount if 0 < amount <= MAX_AMOUNT else None
    if re.fullmatch(r"\d+[.,]\d{1,2}", number):  # 40.5k / 40,5k / 40.50
        amount = round(float(number.replace(",", ".")) * multiplier)
        return amount if 0 < amount <= MAX_AMOUNT else None
    if re.fullmatch(r"\d[\d\s]*", number):
        # space grouping must be real grouping ("40 000"), not "4 0 0 0 0"
        if " " in number and not re.fullmatch(r"\d{1,3}(?: \d{3})+", number):
            return None
        amount = int(re.sub(r"\D", "", number)) * multiplier
        return amount if 0 < amount <= MAX_AMOUNT else None
    return None

def format_salary(value, *, number_only=False, currency=None):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if not math.isfinite(value) or not 1 <= value <= MAX_AMOUNT:
            return None  # nan/inf/True/0.4 are not salaries; never "£0"
        amount = int(round(value))
    else:
        amount = parse_amount(value)
    if not amount:
        return None
    if number_only:
        return str(amount)
    sign = {"GBP": "£", "EUR": "€", "USD": "$", "CAD": "CA$", "CHF": "CHF "}.get(
        str(currency or "").upper(), "")
    return f"{sign}{amount:,}"

def format_date(value, *, label="", field_type=None):
    """ISO date reshaped for the box: date inputs keep ISO; a label that
    shows dd/mm/yyyy or mm/dd/yyyy (or a DE/FR/ES/NL wording) gets that
    order; anything unparseable is returned untouched."""
    raw = str(value or "").strip()
    match = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", raw)
    if not match:
        return raw or None
    year, month, day = (int(part) for part in match.groups())
    try:
        date(year, month, day)
    except ValueError:
        return raw
    if field_type == "date":
        return raw
    hint = _fold(label)
    if "mm dd" in hint or "month day" in hint:
        return f"{month:02d}/{day:02d}/{year:04d}"
    if "dd mm" in hint or "day month" in hint:
        return f"{day:02d}/{month:02d}/{year:04d}"
    if re.search(r"\b(datum|fecha|data)\b", hint):
        return f"{day:02d}.{month:02d}.{year:04d}"
    return raw
