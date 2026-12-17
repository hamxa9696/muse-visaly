"""Value formatting for forms (Bit 4): phone, dates, salary, country names.

Self-contained on purpose: libphonenumber/Babel would add dependency and
data weight for the handful of formats job forms actually demand, and the
candidate's own number/date is already known-good — this only reshapes it
for the box in front of it, never invents digits.
"""

import re
from datetime import date

DIAL = {"GB": "44", "IE": "353", "DE": "49", "FR": "33", "ES": "34", "NL": "31",
        "IT": "39", "CH": "41", "US": "1", "CA": "1", "AU": "61", "PK": "92",
        "IN": "91", "AE": "971", "SA": "966", "QA": "974", "KW": "965",
        "OM": "968", "BH": "973", "SE": "46", "NO": "47", "DK": "45",
        "FI": "358", "PT": "351", "LU": "352", "PL": "48"}
COUNTRY_GROUPS = [
    {"uk", "united kingdom", "great britain", "gb", "britain", "england"},
    {"us", "usa", "united states", "united states of america", "america"},
    {"uae", "united arab emirates", "emirates"},
    {"netherlands", "holland", "the netherlands", "nl"},
    {"germany", "deutschland", "de"},
    {"france", "fr"},
    {"spain", "espana", "es"},
    {"ireland", "eire", "ie"},
    {"pakistan", "pk"},
    {"india", "in"},
    {"canada", "ca"},
]


def _fold(value):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(value or "").casefold()).split())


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


def format_phone(value, *, country=None, national_only=False):
    """+44 7700 900123 shaped for the box; national_only drops the dial code.

    Unknown shapes are returned untouched — never guess digits. An
    extension is never folded into the number, and a trunk 0 after the
    dial code ("+44 07700…") is dropped, not kept as part of the number.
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
    if international:
        known = dial_code("+" + digits, country=country)
        if known:
            rest = digits[len(known):]
            if rest.startswith("0") and known != "39":  # trunk 0 (not Italy)
                rest = rest[1:]
            if national_only:
                if str(country or "").upper() in ("US", "CA"):
                    return rest
                return "0" + rest
            grouped = rest[:4] + (" " + rest[4:] if len(rest) > 4 else "")
            return f"+{known} {grouped}"
        return "+" + digits
    if national_only:
        return raw
    return raw


def parse_amount(value):
    """'£40,000', '40k', '40.000 €', '40,000.00', '1.2m' -> int or None.

    A range, a negative, or an ambiguous grouping is None, never a
    guessed figure: a wrong salary is worse than a parked box."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return int(value) if value > 0 else None
    text = str(value or "").casefold().replace("\u00a0", " ").strip()
    if not text or text.startswith("-") or re.search(
            r"\d\s*(?:k|thousand|m|million)?\s*[-–—]\s*\d", text):
        return None  # a range is not one amount
    match = re.search(
        r"(\d[\d\s.,]*)\s*(k|thousand|m|million)?\b", text)
    if not match:
        return None
    number = match.group(1).strip().rstrip(".,")
    multiplier = {"k": 1000, "thousand": 1000,
                  "m": 1_000_000, "million": 1_000_000}.get(
                      match.group(2) or "", 1)
    # grouped thousands with a decimal tail: 40,000.00 / 40.000,50
    grouped = re.fullmatch(r"(\d{1,3}(?:[.,\s]\d{3})+)(?:[.,](\d{1,2}))?",
                           number)
    if grouped:
        amount = int(re.sub(r"\D", "", grouped.group(1)))
        return amount * multiplier or None
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+", number):
        return int(re.sub(r"[.,]", "", number)) * multiplier or None
    if re.fullmatch(r"\d+[.,]\d{1,2}", number):  # 40.5k / 40,5k
        amount = round(float(number.replace(",", ".")) * multiplier)
        return amount or None
    if re.fullmatch(r"\d[\d\s]*", number):
        return int(re.sub(r"\D", "", number)) * multiplier or None
    return None


def format_salary(value, *, number_only=False, currency=None):
    amount = value if isinstance(value, (int, float)) else parse_amount(value)
    if not amount:
        return None
    if number_only:
        return str(int(amount))
    sign = {"GBP": "£", "EUR": "€", "USD": "$", "CAD": "CA$", "CHF": "CHF "}.get(
        str(currency or "").upper(), "")
    return f"{sign}{int(amount):,}"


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
        return f"{month:02d}/{day:02d}/{year}"
    if "dd mm" in hint or "day month" in hint:
        return f"{day:02d}/{month:02d}/{year}"
    if re.search(r"\b(datum|fecha|data)\b", hint):
        return f"{day:02d}.{month:02d}.{year}"
    return raw
