"""Country route rules: salary floors and role-level flags (skill/standards/routes.json).

Rules never delete a job. They add flags that rank it lower within its tier.
"""

import functools
import json
import re

from .market import skill_root

PERIODS = {
    "year": (
        "year",
        "annum",
        "annual",
        "annually",
        "yearly",
        "pa",
        "p.a",
        "jahr",
        "an",
        "anno",
        "vuosi",
    ),
    "month": ("month", "monthly", "mo", "pcm", "monat", "mois", "mese", "kk", "kuukausi"),
    "hour": ("hour", "hourly", "hr", "h", "heure", "stunde", "ora", "tunti"),
}
CURRENCY = {
    "£": "GBP",
    "€": "EUR",
    "$": "USD",  # bare $ is USD unless a Canadian context says otherwise
    "ca$": "CAD",
    "cad$": "CAD",
    "usd": "USD",
    "gbp": "GBP",
    "eur": "EUR",
    "cad": "CAD",
    "chf": "CHF",
    "sek": "SEK",
    "dkk": "DKK",
    "nok": "NOK",
    "aed": "AED",
    "sar": "SAR",
    "qar": "QAR",
}
NUMBER = (r"\d{1,3}(?:[,.\s]\d{3})+(?:[.,]\d{1,2})?(?!\d)"
          r"|\d+(?:[.,]\d{1,2})?\s*[kK](?!\d)|\d{2,9}(?:[.,]\d{1,2})?(?!\d)")
MONEY = r"£|€|ca\$|cad\$|\$|\b(?:gbp|eur|usd|cad|chf|sek|dkk|nok|aed|sar|qar)\b"
SALARY = re.compile(
    rf"(?P<cur>{MONEY})\s*(?P<low>{NUMBER})"
    rf"(?:\s*(?:-|–|to)\s*(?:{MONEY})?\s*(?P<high>{NUMBER}))?"
    r"(?P<tail>[^.\n]{0,40})",
    re.IGNORECASE,
)


@functools.cache
def rules():
    return json.loads((skill_root() / "standards" / "routes.json").read_text(encoding="utf-8"))


def amount(raw):
    raw = raw.strip()
    if raw[-1:] in "kK":
        return float(raw[:-1].strip().replace(",", ".")) * 1000
    digits = re.sub(r"[,.\s](?=\d{3}\b)", "", raw)
    return float(digits.replace(",", "."))


def period_of(tail, value):
    words = [word.strip(".") for word in re.findall(r"[a-zäöü.]+", tail.casefold())]
    # The first period word in the tail decides ("an hour" is hourly,
    # not the French "par an"); a bare "an" only counts after par/per.
    for index, word in enumerate(words[:4]):
        for period, names in PERIODS.items():
            if word in names and not (word == "an" and not (
                    index and words[index - 1] in ("par", "per"))):
                return period
    # No unit stated: only a five-figure amount is safely read as yearly pay.
    return "year" if value >= 15000 else None


def salary(text):
    """Highest stated pay as (amount per year, currency), or None when not clearly stated."""
    best = None
    hours = rules()["hours_per_year"]
    text = text or ""
    for found in SALARY.finditer(text):
        currency = CURRENCY[found["cur"].casefold()]
        if found["cur"] == "$":
            # A bare $ is Canadian only with a Canadian context nearby
            # ("$60,000 CAD", "Toronto, Canada … $60,000"); elsewhere USD.
            around = text[max(0, found.start() - 60):found.end() + 40]
            if re.search(r"\b(cad|canada|canadian)\b", around, re.IGNORECASE):
                currency = "CAD"
        try:
            # A reversed range ("£50k to £40k") still states the higher
            # figure as its top; the highest stated pay is the max.
            value = max(amount(found["low"]),
                        amount(found["high"]) if found["high"] else 0)
        except ValueError:
            continue
        if not 0 < value <= 100_000_000:
            continue
        period = period_of(found["tail"], value)
        if period is None:
            continue
        yearly = value * {"year": 1, "month": 12, "hour": hours}[period]
        if best is None or yearly > best[0]:
            best = (yearly, currency)
    return best


def flags(country, title, description):
    """Route flags for a vacancy: [{flag, why}]. Empty when nothing is known to be wrong."""
    rule = rules()["countries"].get((country or "").upper())
    if not rule:
        return []
    found = []
    title_rule = rule.get("title_flags")
    if title_rule and re.search(title_rule["pattern"], title or "", re.IGNORECASE):
        found.append({"flag": title_rule["flag"], "why": title_rule["why"]})
    if rule.get("always_flag"):
        found.append(dict(rule["always_flag"]))
    floor = rule.get("floor")
    stated = salary(description)
    if floor and stated and stated[1] == floor["currency"]:
        yearly_floor = floor["amount"] * (12 if floor["per"] == "month" else 1)
        if stated[0] < yearly_floor:
            found.append(
                {
                    "flag": "BELOW_VISA_FLOOR",
                    "why": f"Stated pay {stated[0]:,.0f} {stated[1]}/year is below the "
                    f"{rule['route']} floor of {yearly_floor:,.0f} {floor['currency']}/year.",
                }
            )
    return found
