"""Minimal-question onboarding: safe inference from facts the candidate stated.

Only facts the candidate themselves stated are inputs. Nothing is inferred
from a name, photo, language or accent. Ethnicity, sexual orientation,
disability, veteran status, convictions and similar answers are never
inferred: they are asked (with "prefer not to say") or left parked.

Every inferred answer carries plain-words reasoning, a confidence, and the
stated facts it came from. Sensitive, legal and diversity inferences need
the candidate's one-tap confirmation before first use. Correcting a stated
fact recomputes every dependent inference and drops confirmations whose
value or reasoning changed.
"""

import hashlib
import json
import os
import re
from datetime import date
from pathlib import Path

FILE = "inference.json"
COUNTRY_RE = re.compile(r"^[A-Z]{2}$")
# demonyms for the common cases; unknown countries fall back to the name given
DEMONYMS = {
    "PK": "Pakistani", "IN": "Indian", "BD": "Bangladeshi", "GB": "British",
    "IE": "Irish", "US": "American", "CA": "Canadian", "AU": "Australian",
    "DE": "German", "FR": "French", "NL": "Dutch", "AE": "Emirati",
    "SA": "Saudi", "QA": "Qatari", "KW": "Kuwaiti", "OM": "Omani",
    "BH": "Bahraini", "NP": "Nepalese", "LK": "Sri Lankan", "NG": "Nigerian",
    "KE": "Kenyan", "ZA": "South African", "EG": "Egyptian", "TR": "Turkish",
    "PH": "Filipino", "ID": "Indonesian", "MY": "Malaysian", "SG": "Singaporean",
}
COUNTRY_NAMES = {
    "PK": "Pakistan", "IN": "India", "BD": "Bangladesh", "GB": "the UK",
    "IE": "Ireland", "US": "the United States", "CA": "Canada",
    "AU": "Australia", "DE": "Germany", "FR": "France", "NL": "the Netherlands",
    "AE": "the United Arab Emirates", "SA": "Saudi Arabia", "QA": "Qatar",
    "KW": "Kuwait", "OM": "Oman", "BH": "Bahrain",
}
# answers that are asked, never inferred
ASK_ONLY = ("veteran", "disability", "ethnicity", "sexual_orientation",
            "convictions", "marital_status", "caring", "pronouns")
SENSITIVE_KEYS = {"gender", "religion", "nationality"}


def _country(value):
    code = str(value or "").strip().upper()
    return code if COUNTRY_RE.match(code) else None


def _clean_facts(raw):
    raw = raw if isinstance(raw, dict) else {}
    facts = {}
    citizenships = []
    for item in raw.get("citizenships") if isinstance(raw.get("citizenships"), list) else []:
        if isinstance(item, dict):
            code = _country(item.get("country"))
            name = str(item.get("nationality") or "").strip()
        else:
            code, name = _country(item), ""
        if code and code not in [c["country"] for c in citizenships]:
            citizenships.append({"country": code,
                                 "nationality": name or DEMONYMS.get(code, code)})
    facts["citizenships"] = citizenships
    facts["residence_country"] = _country(raw.get("residence_country"))
    permits = []
    for item in raw.get("permits") if isinstance(raw.get("permits"), list) else []:
        if not isinstance(item, dict):
            continue
        code = _country(item.get("country"))
        if not code:
            continue
        expiry = str(item.get("expiry") or "").strip()
        expiry_unknown = item.get("expiry_unknown") is True and not expiry
        if expiry:
            try:
                expiry = date.fromisoformat(expiry).isoformat()
            except ValueError:
                # A corrupt stored expiry must not crash state()/usable()
                # or be claimed as valid: it reads as unknown, is asked
                # about, and never authorises work until corrected.
                expiry, expiry_unknown = None, True
        permits.append({"country": code, "kind": str(item.get("kind") or "work permit"),
                        "expiry": expiry, "expiry_unknown": expiry_unknown,
                        # absent means a work permit as named; a stated
                        # non-boolean ("false") must not read as allowed
                        "work_allowed": item.get("work_allowed", True) is True})
    facts["permits"] = permits
    # True only when the candidate said so in words: "no visa or work permit anywhere else"
    facts["no_permits_elsewhere"] = raw.get("no_permits_elsewhere") is True
    for key in ("gender", "religion"):
        value = str(raw.get(key) or "").strip()
        if value:
            facts[key] = value[:80]
    targets = raw.get("target_countries")
    facts["target_countries"] = [c for c in
                                 (_country(x) for x in
                                  (targets if isinstance(targets, list) else [])) if c]
    licences = {}
    held_map = raw.get("driving_licences")
    for code, held in (held_map if isinstance(held_map, dict) else {}).items():
        code = _country(code)
        if code and isinstance(held, bool):
            licences[code] = held
    facts["driving_licences"] = licences
    stated = {}
    stated_raw = raw.get("stated_answers")
    for key in ASK_ONLY:
        value = str((stated_raw if isinstance(stated_raw, dict) else {}).get(key) or "").strip()
        if value:
            stated[key] = value[:120]
    facts["stated_answers"] = stated
    return facts


def _place(code):
    return COUNTRY_NAMES.get(code, code)


def _inference(key, value, reasoning, confidence, *, sensitive=False, depends=()):
    return {"key": key, "value": value, "reasoning": reasoning,
            "confidence": confidence, "sensitive": sensitive,
            "depends_on": list(depends), "source": "inferred"}


def work_matrix(facts, today=None):
    """Country -> {authorised, needs_sponsorship, reasoning, confidence}.

    Only countries the stated facts decide appear; anything else is unknown
    and must be asked, never assumed either way."""
    today = today or date.today()
    matrix = {}
    for citizen in facts["citizenships"]:
        code = citizen["country"]
        matrix[code] = {"authorised": True, "needs_sponsorship": False,
                        "confidence": 0.99,
                        "reasoning": f"You told us you are a citizen of {_place(code)}, "
                                     "so you can work there without sponsorship."}
    # Several permits for one country merge: a currently valid one that
    # allows work wins over an expired or no-work one, whichever order they
    # were stated in; among valid ones the latest expiry speaks.
    by_country = {}
    for permit in facts["permits"]:
        by_country.setdefault(permit["country"], []).append(permit)
    for code, permits in by_country.items():
        if code in matrix:  # citizenship already decides it
            continue
        def rank(permit):
            expiry = permit.get("expiry")
            expired = bool(expiry and date.fromisoformat(expiry) < today)
            valid = bool(permit.get("work_allowed")) and not expired \
                and not permit.get("expiry_unknown")
            return (valid, expiry or "9999-12-31", not expired)
        permit = max(permits, key=rank)
        expiry = permit.get("expiry")
        if permit.get("expiry_unknown"):
            matrix[code] = {"authorised": False, "needs_sponsorship": True,
                            "confidence": 0.5, "expiry_unknown": True,
                            "reasoning": f"The expiry date stored for your "
                                         f"{permit['kind']} for {_place(code)} could "
                                         "not be read, so Visaly will not claim it "
                                         "lets you work there until you correct it."}
            continue
        if expiry and date.fromisoformat(expiry) < today:
            matrix[code] = {"authorised": False, "needs_sponsorship": True,
                            "confidence": 0.9, "expired": True,
                            "reasoning": f"You told us your {permit['kind']} for "
                                         f"{_place(code)} ended on {expiry}, so it no "
                                         "longer lets you work there."}
        elif permit.get("work_allowed"):
            until = f" until {expiry}" if expiry else ""
            matrix[code] = {"authorised": True, "needs_sponsorship": False,
                            "confidence": 0.95 if expiry else 0.85,
                            "reasoning": f"You told us you hold a {permit['kind']} for "
                                         f"{_place(code)}{until}, so you can work there "
                                         "without sponsorship."}
        else:
            matrix[code] = {"authorised": False, "needs_sponsorship": True,
                            "confidence": 0.9,
                            "reasoning": f"You told us your {permit['kind']} for "
                                         f"{_place(code)} does not allow work, so you "
                                         "would need sponsorship there."}
    return matrix


def infer(facts, today=None):
    """All safe inferences from stated facts, plus what still must be asked."""
    facts = _clean_facts(facts)
    out = []
    contradictions = []
    citizens = [c["country"] for c in facts["citizenships"]]
    residence = facts["residence_country"]
    if residence and citizens and residence not in citizens and not facts["permits"] \
            and facts["no_permits_elsewhere"]:
        contradictions.append(
            f"You live in {_place(residence)} but said you hold no visa or permit "
            "anywhere and are not a citizen there. One of those needs correcting "
            "before Visaly answers work questions.")
    foreign_permits = [p for p in facts["permits"] if p["country"] not in citizens]
    if facts["no_permits_elsewhere"] and foreign_permits:
        places = ", ".join(sorted({_place(p["country"]) for p in foreign_permits}))
        contradictions.append(
            f"You said you hold no visa or work permit for any other country, "
            f"but also told us about a permit for {places}. One of those needs "
            "correcting before Visaly answers work questions.")
    if facts["citizenships"]:
        names = [c["nationality"] for c in facts["citizenships"]]
        out.append(_inference(
            "nationality", names[0] if len(names) == 1 else ", ".join(names),
            "You told us your citizenship is "
            + ", ".join(_place(c) for c in citizens)
            + f", so your nationality is {' and '.join(names)}.",
            0.99, sensitive=True, depends=["citizenships"]))
    matrix = work_matrix(facts, today)
    for code, row in sorted(matrix.items()):
        out.append(_inference(
            f"work_authorisation.{code}", row["authorised"], row["reasoning"],
            row["confidence"], sensitive=True, depends=["citizenships", "permits"]))
        out.append(_inference(
            f"needs_sponsorship.{code}", row["needs_sponsorship"], row["reasoning"],
            row["confidence"], sensitive=True, depends=["citizenships", "permits"]))
    if facts["no_permits_elsewhere"] and citizens and not foreign_permits:
        home = " or ".join(_place(c) for c in citizens)
        out.append(_inference(
            "needs_sponsorship.default", True,
            f"You told us you live in {_place(residence) if residence else home} and "
            "hold no visa or work permit for any other country, so outside "
            f"{home} you would need an employer to sponsor you.",
            0.95, sensitive=True,
            depends=["citizenships", "residence_country", "no_permits_elsewhere"]))
        out.append(_inference(
            "work_authorisation.default", False,
            "You told us you hold no visa or work permit outside "
            f"{home}, so you are not yet authorised to work in other countries.",
            0.95, sensitive=True,
            depends=["citizenships", "no_permits_elsewhere"]))
    for key in ("gender", "religion"):
        if facts.get(key):
            out.append(_inference(
                key, facts[key],
                f"You told us this yourself ({key}: {facts[key]}). Visaly will "
                "only use it on diversity questions after you confirm it once.",
                1.0, sensitive=True, depends=[key]))
    for code, held in sorted(facts["driving_licences"].items()):
        out.append(_inference(
            f"driving_licence.{code}", held,
            f"You told us you {'hold' if held else 'do not hold'} a driving "
            f"licence for {_place(code)}.", 1.0, depends=["driving_licences"]))
    return {"inferences": out, "contradictions": contradictions,
            "work_matrix": matrix, "questions": questions(facts, out, contradictions)}


def questions(facts, inferences=None, contradictions=()):
    """The grouped, smart set of things that cannot be inferred. Relevant
    countries only: targets, residence and citizenships."""
    facts = _clean_facts(facts)
    relevant = list(dict.fromkeys(
        facts["target_countries"]
        + ([facts["residence_country"]] if facts["residence_country"] else [])
        + [c["country"] for c in facts["citizenships"]]))
    asked = []
    if not facts["citizenships"]:
        asked.append({"key": "citizenships", "group": "Where you can work",
                      "words": "Which country or countries are you a citizen of?"})
    if not facts["residence_country"]:
        asked.append({"key": "residence_country", "group": "Where you can work",
                      "words": "Which country do you live in now?"})
    if not facts["permits"] and not facts["no_permits_elsewhere"]:
        asked.append({"key": "permits", "group": "Where you can work",
                      "words": "Do you hold a visa or work permit for any country "
                               "you are not a citizen of? If yes, which country, "
                               "and when does it end? If no, say so once and "
                               "Visaly will not ask again."})
    for permit in facts["permits"]:
        if not permit.get("expiry"):
            asked.append({"key": f"permit_expiry.{permit['country']}",
                          "group": "Where you can work",
                          "words": f"When does your {permit['kind']} for "
                                   f"{_place(permit['country'])} end? "
                                   "Visaly asks so it never claims a permit "
                                   "that has run out."})
    for code in relevant:
        if code not in facts["driving_licences"]:
            asked.append({"key": f"driving_licence.{code}", "group": "Driving",
                          "words": f"Do you hold a driving licence for "
                                   f"{_place(code)}? Yes or no — licences do not "
                                   "carry across countries, so Visaly asks per "
                                   "country instead of guessing."})
    labels = {"veteran": "Are you a veteran or serving member of the armed forces?",
              "disability": "Do you have a disability or long-term condition "
                            "you want employers to know about?",
              "ethnicity": "How do you describe your ethnic background?",
              "sexual_orientation": "How do you describe your sexual orientation?",
              "convictions": "Do you have any criminal convictions?",
              "marital_status": "What is your marital status?",
              "caring": "Do you have caring responsibilities?",
              "pronouns": "Which pronouns should employers use for you?"}
    for key in ASK_ONLY:
        if key not in facts["stated_answers"]:
            asked.append({"key": key, "group": "Only you can say",
                          "words": labels[key] + " You can always choose "
                                   "\u201cPrefer not to say\u201d, and Visaly "
                                   "never guesses this."})
    if contradictions:
        asked.insert(0, {"key": "contradiction", "group": "One thing to fix",
                         "words": contradictions[0]})
    return asked


def _fingerprint(item):
    # The effective value: an override is part of what was confirmed, so
    # changing the correction after confirming changes the fingerprint.
    raw = json.dumps([item["key"], item["value"], item["reasoning"],
                      bool(item.get("overridden"))],
                     ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _override_fits(item, value):
    """A correction of the same kind as the inference it replaces: a boolean
    answer stays boolean ("false" is not False), a words answer stays words."""
    if isinstance(item["value"], bool):
        return isinstance(value, bool)
    if isinstance(item["value"], str):
        return isinstance(value, str) and bool(value.strip())
    return type(value) is type(item["value"])


def _effective(data, today=None):
    """Inferences with the candidate's corrections applied, before any
    confirmation state is read from them."""
    items = infer(data["facts"], today)["inferences"]
    for item in items:
        if item["key"] in data["overrides"] and _override_fits(
                item, data["overrides"][item["key"]]):
            item["value"] = data["overrides"][item["key"]]
            item["overridden"] = True
            item["source"] = "candidate"
    return items


def load(folder):
    path = Path(folder) / FILE
    try:
        data = json.loads(path.read_text("utf-8")) if path.is_file() else {}
    except (ValueError, OSError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    confirmed = data.get("confirmed")
    overrides = data.get("overrides")
    return {"facts": _clean_facts(data.get("facts") or {}),
            "confirmed": dict(confirmed) if isinstance(confirmed, dict) else {},
            "overrides": dict(overrides) if isinstance(overrides, dict) else {}}


def _save(folder, data):
    path = Path(folder) / FILE
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8")
    os.chmod(path, 0o600)


def state(folder, today=None):
    """Facts, inferences with confirmation state, and the questions left."""
    data = load(folder)
    result = infer(data["facts"], today)
    result["inferences"] = _effective(data, today)
    for item in result["inferences"]:
        item["fingerprint"] = _fingerprint(item)
        # The candidate's own correction is their statement, not an
        # inference: it is usable at once, and its fingerprint (above)
        # binds that exact corrected value.
        item["confirmed"] = bool(item.get("overridden")) or \
            data["confirmed"].get(item["key"]) == item["fingerprint"]
        item["needs_confirmation"] = bool(item["sensitive"] and not item["confirmed"])
    result["facts"] = data["facts"]
    result["ready"] = not result["contradictions"]
    return result


def record_facts(folder, raw, today=None):
    """Save stated facts (merged). Confirmations whose inference value or
    reasoning changed are dropped, so a correction retracts dependents."""
    data = load(folder)
    before = {i["key"]: _fingerprint(i) for i in _effective(data, today)}
    merged = {**data["facts"], **(raw if isinstance(raw, dict) else {})}
    for item in merged.get("permits") if isinstance(merged.get("permits"), list) else []:
        expiry = str(item.get("expiry") or "").strip() if isinstance(item, dict) else ""
        if expiry:
            try:
                date.fromisoformat(expiry)
            except ValueError:
                raise ValueError(
                    f"Permit expiry {expiry!r} is not a date like 2027-01-05.") from None
    data["facts"] = _clean_facts(merged)
    after = {i["key"]: _fingerprint(i) for i in _effective(data, today)}
    data["confirmed"] = {k: v for k, v in data["confirmed"].items()
                         if after.get(k) == v == before.get(k)}
    _save(folder, data)
    return state(folder, today)


def confirm(folder, keys, today=None):
    data = load(folder)
    current = {i["key"]: _fingerprint(i) for i in _effective(data, today)}
    for key in keys or []:
        if key in current:
            data["confirmed"][key] = current[key]
    _save(folder, data)
    return state(folder, today)


def override(folder, key, value, today=None):
    """The candidate's correction wins over any inference, permanently."""
    data = load(folder)
    for item in infer(data["facts"], today)["inferences"]:
        if item["key"] == str(key) and not _override_fits(item, value):
            raise ValueError("That correction does not fit the answer it replaces.")
    data["overrides"][str(key)] = value
    _save(folder, data)
    return state(folder, today)


def usable(folder, today=None):
    """Inferences Visaly may answer with now: non-sensitive, or sensitive
    and confirmed. Unconfirmed sensitive/legal/diversity answers park."""
    result = state(folder, today)
    if result["contradictions"]:
        return {}
    return {i["key"]: i for i in result["inferences"]
            if not i["needs_confirmation"]}


def needs_sponsorship(folder, country, today=None):
    """True/False from the matrix, else the stated no-permits default, else None."""
    items = usable(folder, today)
    code = _country(country)
    if code and code in work_matrix(load(folder)["facts"], today) \
            and f"needs_sponsorship.{code}" not in items:
        return None  # decided by the matrix but not yet confirmed: ask, do not
        # fall through to the no-permits default for their own country
    for key in (f"needs_sponsorship.{code}" if code else "", "needs_sponsorship.default"):
        if key in items:
            return bool(items[key]["value"])
    return None
