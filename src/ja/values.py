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


def country_option(options, wanted):
    """The form's own wording for a country, via synonym groups; else None."""
    target = _fold(wanted)
    if not target:
        return None
    group = next((g for g in COUNTRY_GROUPS if target in g), {target})
    hits = [o for o in options or [] if _fold(o) in group]
    return hits[0] if len(hits) == 1 else None


def format_phone(value, *, country=None, national_only=False):
    """+44 7700 900123 shaped for the box; national_only drops the dial code.

    Unknown shapes are returned untouched — never guess digits.
    """
    raw = str(value or "").strip()
    digits = re.sub(r"\D", "", raw)
    if len(digits) < 7:
        return raw or None
    code = DIAL.get(str(country or "").upper())
    international = raw.startswith("+") or digits.startswith("00")
    if digits.startswith("00"):
        digits = digits[2:]
    if not international and code and digits.startswith("0"):
        digits = code + digits[1:]
        international = True
    if national_only and code and digits.startswith(code):
        national = digits[len(code):]
        return "0" + national if country and str(country).upper() != "US" else national
    if international:
        for known in sorted(set(DIAL.values()), key=len, reverse=True):
            if digits.startswith(known) and len(digits) > len(known) + 5:
                rest = digits[len(known):]
                grouped = rest[:4] + (" " + rest[4:] if len(rest) > 4 else "")
                return f"+{known} {grouped}"
        return "+" + digits
    return raw


def parse_amount(value):
    """'£40,000', '40k', '40.000 €', '1,5 lakh' (no) -> int amount or None."""
    text = str(value or "").casefold().replace("\u00a0", " ")
    match = re.search(r"(\d[\d\s.,]*)\s*(k|thousand)?\b", text)
    if not match:
        return None
    number = match.group(1).strip()
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+", number):  # 40,000 / 40.000 thousands
        amount = int(re.sub(r"[.,]", "", number))
    elif re.fullmatch(r"\d+[.,]\d{1,2}", number):  # 40.5 (with k) / 40,5
        amount = round(float(number.replace(",", ".")) * (1000 if match.group(2) else 1))
        return amount
    else:
        amount = int(re.sub(r"\D", "", number) or 0)
    if match.group(2):
        amount *= 1000
    return amount or None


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
