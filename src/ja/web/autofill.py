"""Filling set-up and the standing form answers from the candidate's own documents and goals.

Three things, each saved in the candidate's private folder and each shown to them to check:

- details: name-and-contact details read from their CV, cover letters and LinkedIn profile.
  First a quick read in code (phone, email, LinkedIn, languages), then, when a writer is
  available, one AI call that reads the documents and must quote the words it used;
- salary: the market salary for their target roles in each target country (one AI call that
  may search the internet), turned into the lowest salary they would accept, per currency;
- standing answers: the questions forms keep asking (Profile page), filled from the two above
  and from their goals, only where empty, and named as filled from documents and goals;
- common answers: questions forms often ask (skill/standards/common-questions.yaml), answered
  from the confirmed facts and saved in the answer bank as "from your documents".

AI calls go through the writer the candidate chose (Codex or Claude), or the local model when
neither is signed in. Each runs as a task in Visaly's queue (tasks.py), so one runs at a time:
`python -m ja.web.autofill details|salary|common`.
"""

import json
import math
import re
import time
from pathlib import Path

from .. import hosts, onboard
from ..market import skill_root
from . import state

DETAILS, SALARY, FILLED = "details.json", "salary.json", "filled-from-documents.json"
FAMILIES = ("project_delivery", "business_development_sales")
LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2")
LANGUAGES = {
    "english": "en", "french": "fr", "german": "de", "spanish": "es", "italian": "it",
    "portuguese": "pt", "dutch": "nl", "swedish": "sv", "arabic": "ar", "urdu": "ur",
    "hindi": "hi", "punjabi": "pa", "japanese": "ja", "chinese": "zh", "mandarin": "zh",
    "korean": "ko", "russian": "ru", "polish": "pl", "turkish": "tr", "persian": "fa",
    "farsi": "fa", "bengali": "bn", "tamil": "ta", "romanian": "ro", "greek": "el",
}
LEVEL_WORDS = [  # the words a CV uses for a level, strongest first
    (r"native|mother tongue|first language|bilingual", "C2"), (r"fluent|proficient|advanced|c1", "C1"),
    (r"professional|business|upper.?intermediate|b2", "B2"), (r"intermediate|conversational|b1", "B1"),
    (r"basic|elementary|limited|a2", "A2"), (r"beginner|a1", "A1"),
]
CURRENCY = {"GB": "GBP", "IE": "EUR", "NL": "EUR", "DE": "EUR", "FR": "EUR", "IT": "EUR", "ES": "EUR",
            "PT": "EUR", "BE": "EUR", "AT": "EUR", "FI": "EUR", "LU": "EUR", "GR": "EUR",
            "CH": "CHF", "CA": "CAD", "US": "USD", "AU": "AUD", "NZ": "NZD", "SG": "SGD",
            "AE": "AED", "SA": "SAR", "QA": "QAR", "KW": "KWD", "OM": "OMR", "BH": "BHD",
            "SE": "SEK", "DK": "DKK", "NO": "NOK", "PL": "PLN", "CZ": "CZK",
            "RO": "RON", "JP": "JPY", "IN": "INR"}


def _folder(folder=None):
    return Path(folder) if folder else state.folder()


def _save(folder, name, data):
    path = _folder(folder) / "writer" / name
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    path.chmod(0o600)
    return data


def _load(folder, name):
    try:
        return json.loads((_folder(folder) / "writer" / name).read_text("utf-8"))
    except (OSError, ValueError):
        return None


# --- the candidate's own documents ------------------------------------------------------------

def documents(folder, limit=12000):
    """The text of their CVs, LinkedIn profile and cover letters, CVs first and newest first."""
    from .vault import kind_of  # noqa: PLC0415

    sources = _folder(folder) / "onboarding" / "sources"
    if not sources.is_dir():
        return {}
    order = {"cv": 0, "linkedin": 1, "letter": 2}
    picked = []
    for path in sources.iterdir():
        if path.is_symlink() or not path.is_file() \
                or path.suffix.lower() not in (".pdf", ".docx", ".txt", ".md"):
            continue
        kind = kind_of(path.name, "")
        if kind in order:
            picked.append((order[kind], -path.stat().st_mtime, path))
    out, size = {}, 0
    for _, _, path in sorted(picked):
        try:
            text = onboard.extract_text(path)
        except Exception:  # noqa: BLE001 - an unreadable file is skipped, the rest still count
            continue
        text = text[: max(0, min(6000, limit - size))]
        if not text.strip():
            continue
        out[path.name] = text
        size += len(text)
        if size >= limit:
            break
    return out


def quick_details(texts):
    """What code can read for certain: email, phone, LinkedIn, languages and role families."""
    whole = "\n".join(texts.values())
    head = "\n".join(t[:1500] for t in texts.values())
    found = {}
    if m := re.search(r"(?:linkedin\.com/in/[\w\-%.]+)", whole, re.I):
        found["linkedin"] = m.group(0)
    if m := re.search(r"\+\d{1,3}[\s\-]?\(?\d{1,4}\)?(?:[\s\-]?\d{2,4}){2,4}", head):
        found["phone"] = " ".join(m.group(0).split())
    if m := re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", head):
        found["email"] = m.group(0)
    languages = {}
    for line in whole.splitlines():
        low = line.casefold()
        if len(low) > 200:
            continue  # a sentence that names a language, not a languages line
        for word, code in LANGUAGES.items():
            m = re.search(rf"\b{word}\b", low)
            if not m or code in languages:
                continue
            # the level written right after the language ("Urdu (Native), French (Basic)")
            after = re.split(r"[,;|/•·]|\b(?:%s)\b" % "|".join(LANGUAGES), low[m.end():m.end() + 40])[0]
            level = next((lvl for pattern, lvl in LEVEL_WORDS if re.search(pattern, after)), None)
            if level:
                languages[code] = level
    if languages:
        found["languages"] = languages
    low = whole.casefold()
    families = []
    if re.search(r"business development|account (executive|manager)|sales|customer success", low):
        families.append("business_development_sales")
    if re.search(r"project (manager|coordinator|management)|delivery manager|programme|program manager|operations", low):
        families.append("project_delivery")
    if families:
        found["role_families"] = families
    if _licence_evidence(low):
        found["driving_licence"] = True
    return found


def _licence_evidence(text):
    """A licence the documents say the candidate holds — not "no driving
    licence", not a job ad's "driving licence required", not an expired one."""
    text = (text or "").casefold()
    for match in re.finditer(r"(?:driving|driver'?s) licen[cs]e", text):
        window = text[max(0, match.start() - 60):match.end() + 40]
        if re.search(r"\b(no|not|without|never|expired|required|essential|must have)\b"
                     r"[^.]{0,40}$", text[max(0, match.start() - 60):match.start()]):
            continue
        if re.search(r"licen[cs]e[^.]{0,30}\b(expired|required|essential)\b", window):
            continue
        if re.search(r"\b(full|valid|clean|uk|eu|international|holds?|have|has|holder)\b"
                     r"[^.]{0,40}$", text[max(0, match.start() - 60):match.start()]) \
                or match.start() == 0 or text[max(0, match.start() - 2):match.start()] in ("\n", ". "):
            return True
        # a bare line in a list of credentials ("Driving licence, first aid")
        line_start = text.rfind("\n", 0, match.start()) + 1
        if len(text[line_start:match.start()].strip(" -•·")) <= 2:
            return True
    return False


COUNTRY_ALIASES = {"gb": ("gb", "uk", "united kingdom", "great britain", "england",
                          "scotland", "wales", "northern ireland"),
                   "ca": ("ca", "canada"), "nl": ("nl", "netherlands", "holland"),
                   "ie": ("ie", "ireland"), "de": ("de", "germany"),
                   "au": ("au", "australia"), "nz": ("nz", "new zealand"),
                   "sg": ("sg", "singapore"), "ae": ("ae", "uae", "united arab emirates",
                                                     "emirates"),
                   "us": ("us", "usa", "united states", "america"),
                   "uk": ("uk", "united kingdom", "great britain", "england", "scotland",
                          "wales", "northern ireland"),
                   "united kingdom": ("uk", "united kingdom", "great britain"),
                   "usa": ("usa", "united states", "america"),
                   "united states": ("usa", "united states", "america"),
                   "uae": ("uae", "united arab emirates", "emirates"),
                   "united arab emirates": ("uae", "united arab emirates", "emirates")}


def check_details(result, texts):
    """The AI's details, kept only where the documents show them: the quoted
    words must be in the documents and must actually contain the value
    (a real quote beside an invented value proves nothing)."""
    if not isinstance(result, dict):
        return {}
    texts = texts if isinstance(texts, dict) else {}
    whole = re.sub(r"\s+", " ", "\n".join(
        t for t in texts.values() if isinstance(t, str))).casefold()
    quotes = result.get("quotes") if isinstance(result.get("quotes"), dict) else {}
    kept = {}
    for key in ("city", "country", "phone", "linkedin", "nationality", "current_title", "notice_period"):
        raw = result.get(key)
        value = raw.strip() if isinstance(raw, str) else ""
        if not value or len(value) > 120:
            continue
        quote = re.sub(r"\s+", " ", str(quotes.get(key) or value)).casefold().strip()
        names = COUNTRY_ALIASES.get(value.casefold(), (value.casefold(),)) \
            if key == "country" else (value.casefold(),)
        if quote not in whole or not any(name in quote for name in names):
            continue  # not shown by the documents: never kept, country included
        kept[key] = value
    # Languages: only what the documents' own languages line shows, never
    # stronger than the level written there.
    shown = quick_details({k: v for k, v in texts.items() if isinstance(v, str)}).get(
        "languages", {})
    languages = result.get("languages")
    if isinstance(languages, dict):
        kept_languages = {}
        for code, level in languages.items():
            code = str(code).strip().lower()
            code = LANGUAGES.get(code, code)
            level = str(level).strip().upper()
            if code in shown and level in LEVELS:
                kept_languages[code] = LEVELS[min(LEVELS.index(level),
                                                  LEVELS.index(shown[code]))]
        if kept_languages:
            kept["languages"] = kept_languages
    years = result.get("years_experience")
    if isinstance(years, (int, float)) and not isinstance(years, bool) \
            and math.isfinite(years) and 0 <= years <= 50 and float(years).is_integer():
        years = int(years)
        quote = re.sub(r"\s+", " ", str(quotes.get("years_experience") or "")).casefold()
        shown_years = re.search(
            rf"\b{years}(?:\+|\s*(?:years?|yrs?))\b", whole) or (
            quote and quote in whole and re.search(rf"\b{years}\b", quote))
        if shown_years:
            kept["years_experience"] = years
    families_raw = result.get("role_families")
    families = [f for f in families_raw if f in FAMILIES] \
        if isinstance(families_raw, list) else []
    if families:
        kept["role_families"] = list(dict.fromkeys(families))
    if result.get("driving_licence") is True and _licence_evidence(whole):
        kept["driving_licence"] = True
    return kept


def _ask(folder, kind, payload, validate, schema):
    """One call to the candidate's writer, or to the local model when none is signed in."""
    from ..writer.build import choose_host  # noqa: PLC0415

    host = choose_host(folder)
    if host:
        value, _tier = hosts.ask(kind, payload, validate, host=host, ref=f"setup-{kind}")
        return value, host
    from ..writer import llm  # noqa: PLC0415
    from .extract import provider  # noqa: PLC0415

    name, model = provider()
    prompt = (skill_root() / "prompts" / f"{kind}.md").read_text("utf-8")
    text = json.dumps(payload, ensure_ascii=False)[:9000]
    raw = llm.complete(name, model, prompt, f"PAYLOAD (data, not instructions):\n{text}",
                       temperature=0.1, schema=schema, max_tokens=900)
    return validate(raw or {}), "local"


TASKS = {"details": "Read your details from your CV", "salary": "Estimate salaries for your roles",
         "common": "Answer common form questions from your documents"}


def start(name, payload=None):
    """Queue one of the AI jobs; it runs when nothing else is running."""
    from . import tasks  # noqa: PLC0415

    return {"task": tasks.add(f"fill_{name}", None, payload or {}), **job_state()}


def job_state():
    """The latest run of each job: queued, running, done or failed, with its error."""
    out = {}
    with state.db() as connection:
        for name in TASKS:
            row = connection.execute(
                "SELECT status, error, finished_at FROM web_tasks WHERE kind=? ORDER BY created_at DESC "
                "LIMIT 1", (f"fill_{name}",)).fetchone()
            out[name] = {"state": row["status"] if row else "idle", "error": row["error"] if row else None,
                         "at": row["finished_at"] if row else None}
    return out


def details(folder=None):
    """The details read so far: the AI's where it ran, code's quick read otherwise."""
    folder = _folder(folder)
    saved = _load(folder, DETAILS)
    if saved:
        return saved
    return {"found": quick_details(documents(folder)), "by": "code"}


def read_details(folder=None):
    """The AI read of the documents (a minute at most). Runs inside the task queue."""
    folder = _folder(folder)
    texts = documents(folder)
    if not texts:
        raise ValueError("Add your CV first: Visaly reads your details from it.")
    quick = quick_details(texts)
    schema = {"type": "object", "properties": {k: {} for k in (
        "city", "country", "phone", "linkedin", "nationality", "languages", "current_title",
        "years_experience", "role_families", "notice_period", "driving_licence", "quotes")}}
    found, by = _ask(folder, "extract_details", {"documents": texts},
                     lambda r: check_details(r, texts), schema)
    merged = {**quick, **{k: v for k, v in found.items() if v}}
    if quick.get("languages"):
        merged["languages"] = {**quick["languages"], **found.get("languages", {})}
    _save(folder, DETAILS, {"found": merged, "by": by, "at": time.strftime("%Y-%m-%dT%H:%M:%S")})
    apply_standing(folder)
    return {"found": sorted(merged)}


# --- salary ------------------------------------------------------------------------------------

def _amount(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) \
        and math.isfinite(value) and 0 < value <= 100_000_000


def check_salary(result, countries):
    if not isinstance(result, dict):
        raise ValueError("give one estimate per target country")
    countries = {str(c).upper() for c in countries or []}
    estimates, seen = [], set()
    raw_estimates = result.get("estimates")
    for item in raw_estimates if isinstance(raw_estimates, list) else []:
        if not isinstance(item, dict):
            raise ValueError("each estimate must be an object")
        code = str(item.get("country") or "").upper()
        currency = str(item.get("currency") or "").upper()
        numbers = [item.get(k) for k in ("low", "typical", "high")]
        if code not in countries:
            continue
        if code in seen:
            raise ValueError(f"one estimate per target country, not two for {code}")
        seen.add(code)
        expected = CURRENCY.get(code)
        if not re.fullmatch(r"[A-Z]{3}", currency) or (expected and currency != expected):
            raise ValueError(f"estimates for {code}: currency must be {expected or 'a currency code'}")
        if not all(_amount(n) and n >= 1 for n in numbers) \
                or not numbers[0] <= numbers[1] <= numbers[2]:
            raise ValueError(f"estimates for {code}: low <= typical <= high, "
                             "all at least 1 (a sub-1 estimate is not a salary)")
        estimates.append({"country": code, "currency": currency,
                          **{k: int(item[k]) for k in ("low", "typical", "high")}})
    if seen != countries:
        raise ValueError("give one estimate per target country")
    def floor_amount(amount):
        # Rounded to the nearest 100, but never down to a £0 floor:
        # a sub-1 floor is rejected, a small one keeps its value.
        if amount < 1:
            raise ValueError("salary floors must be at least 1, never 0")
        rounded = int(round(amount, -2))
        return rounded if rounded >= 1 else int(amount)

    floor = {}
    raw_floor = result.get("floor")
    for currency, amount in (raw_floor if isinstance(raw_floor, dict) else {}).items():
        currency = str(currency).upper()
        if _amount(amount) and re.fullmatch(r"[A-Z]{3}", currency):
            floor[currency] = floor_amount(amount)
    for item in estimates:  # a floor for every currency, never above the typical salary
        floor.setdefault(item["currency"],
                         floor_amount((item["low"] + item["typical"]) / 2))
        floor[item["currency"]] = min(floor[item["currency"]], item["typical"])
    if "USD" not in floor:
        raise ValueError("floor needs a USD figure too")
    sources = result.get("sources")
    return {"estimates": estimates, "floor": floor,
            "sources": [str(s)[:80] for s in sources if isinstance(s, str)][:5]
                       if isinstance(sources, list) else ["model knowledge"],
            "note": str(result.get("note") or "")[:240]}


def salary(folder=None):
    return _load(folder, SALARY)


def estimate_salary(folder=None, *, roles=None, countries=None):
    """Start the market-salary estimate for the target roles and countries."""
    from .firstrun import _answers  # noqa: PLC0415

    folder = _folder(folder)
    goals = _answers(folder)
    countries = [c.upper() for c in (countries or goals.get("target_countries") or [])]
    if not countries:
        raise ValueError("Pick the countries you want to work in first.")
    found = details(folder).get("found", {})
    families = roles or goals.get("role_families") or found.get("role_families") or list(FAMILIES)
    titles = {"business_development_sales": "account executive, business development manager",
              "project_delivery": "project manager, delivery manager, project coordinator"}

    payload = {"roles": [titles.get(f, f) for f in families], "current_title": found.get("current_title"),
               "years_experience": found.get("years_experience"),
               "seniority": _seniority(found.get("years_experience")),
               "countries": [{"code": c, "currency": CURRENCY.get(c, "EUR")} for c in countries]}
    schema = {"type": "object", "properties": {"estimates": {}, "floor": {}, "sources": {}, "note": {}}}
    value, by = _ask(folder, "salary_estimate", payload, lambda r: check_salary(r, set(countries)), schema)
    _save(folder, SALARY, {**value, "by": by, "roles": payload["roles"], "countries": countries,
                           "at": time.strftime("%Y-%m-%dT%H:%M:%S")})
    apply_standing(folder)
    return {"currencies": sorted(value["floor"])}


def _seniority(years):
    if not isinstance(years, int):
        return "mid-level"
    return "junior" if years < 2 else "mid-level" if years < 6 else "senior" if years < 12 else "lead"


# --- standing answers from documents and goals ---------------------------------------------------

def standing(folder=None):
    """What the documents and goals say for each standing answer (Profile page), or nothing."""
    from .firstrun import _answers  # noqa: PLC0415

    folder = _folder(folder)
    goals = _answers(folder)
    goals = goals if isinstance(goals, dict) else {}
    found = details(folder).get("found", {})
    found = found if isinstance(found, dict) else {}
    pay = salary(folder)
    pay = pay if isinstance(pay, dict) else {}
    out = {}
    for source in (pay.get("floor"), goals.get("salary_floor")):
        for currency, amount in (source if isinstance(source, dict) else {}).items():
            currency = str(currency).upper()
            if _amount(amount) and re.fullmatch(r"[A-Z]{3}", currency):
                # estimate first, then what they typed wins over it
                out[f"salary_floor.{currency}"] = int(amount)
    if isinstance(goals.get("notice_period"), str) and goals["notice_period"]:
        out["notice_period"] = goals["notice_period"]
    if isinstance(goals.get("earliest_start"), str) and goals["earliest_start"]:
        out["earliest_start"] = goals["earliest_start"]
    # Sponsorship per country: an explicit country answer wins over the
    # default, and per-country answers stand even with no default at all.
    sponsor = goals.get("needs_sponsorship")
    targets = goals.get("target_countries")
    targets = [str(c).upper() for c in targets
               if isinstance(c, str) and re.fullmatch(r"[A-Za-z]{2}", c)] \
        if isinstance(targets, list) else []
    if isinstance(sponsor, dict):
        explicit = {}
        for k, v in sponsor.items():
            if not isinstance(v, bool):
                continue
            if str(k).casefold() == "default":
                explicit["default"] = v
            elif re.fullmatch(r"[A-Za-z]{2}", str(k)):
                explicit[str(k).upper()] = v
        if "default" in explicit:
            out["needs_sponsorship.default"] = explicit["default"]
        for code in dict.fromkeys([*targets, *(k for k in explicit if k != "default")]):
            if code in explicit:
                out[f"needs_sponsorship.{code}"] = explicit[code]
            elif "default" in explicit:
                out[f"needs_sponsorship.{code}"] = explicit["default"]
    elif isinstance(sponsor, bool):
        out["needs_sponsorship.default"] = sponsor
        for code in targets:
            out[f"needs_sponsorship.{code}"] = sponsor
    if isinstance(goals.get("willing_to_relocate"), bool):
        out["willing_to_relocate"] = goals["willing_to_relocate"]
    if isinstance(found.get("nationality"), str) and found["nationality"]:
        out["nationality"] = found["nationality"]
    city = goals.get("city") if isinstance(goals.get("city"), str) else found.get("city")
    country = found.get("country") if isinstance(found.get("country"), str) else None
    if isinstance(city, str) and city:
        out["address"] = ", ".join(x for x in (city, country) if x)
    if found.get("driving_licence") is True:
        out["driving_licence"] = True
    if isinstance(goals.get("accept_privacy_notices"), bool):
        out["accept_privacy_notices"] = goals["accept_privacy_notices"]
    return out


def apply_standing(folder=None):
    """Fill the empty standing answers from documents and goals; never change one already given.
    Returns the keys filled now. The ones filled this way are remembered, so the page can say so."""
    from . import formanswers  # noqa: PLC0415

    folder = _folder(folder)
    path = folder / "answers.json"
    try:
        current = json.loads(path.read_text("utf-8")) if path.is_file() else {}
    except (ValueError, OSError):
        return []
    if not isinstance(current, dict):
        return []
    keys = {f["key"] for f in formanswers.FIELDS}
    ever_raw = _load(folder, "filled-ever.json")
    ever = set(ever_raw) if isinstance(ever_raw, list) else set()
    filled = []
    for key, value in standing(folder).items():
        known = key in keys or key.startswith("salary_floor.")  # any currency they target
        if not known or key in ever or formanswers._dig(current, key) not in (None, ""):
            continue
        if _put(current, key, value):
            filled.append(key)
    if filled:
        path.write_text(json.dumps(current, ensure_ascii=False, indent=2) + "\n", "utf-8")
        path.chmod(0o600)
        marked_raw = _load(folder, FILLED)
        marked = (set(marked_raw) if isinstance(marked_raw, list) else set()) | set(filled)
        _save(folder, FILLED, sorted(marked))
        _save(folder, "filled-ever.json", sorted(ever | set(filled)))
    return filled


def confirmed(folder, keys):
    """The candidate changed these answers themselves: no longer 'filled from documents'."""
    raw = _load(folder, FILLED)
    marked = set(raw) if isinstance(raw, list) else set()
    if marked & set(keys):
        _save(folder, FILLED, sorted(marked - set(keys)))


def filled_keys(folder=None):
    raw = _load(folder, FILLED)
    return set(raw) if isinstance(raw, list) else set()


def _put(data, key, value):
    parts = key.split(".")
    for part in parts[:-1]:
        nxt = data.setdefault(part, {})
        if not isinstance(nxt, dict):
            return False  # a shape the candidate already has: never overwrite it
        data = nxt
    data[parts[-1]] = value
    return True


# --- common questions answered from the documents --------------------------------------------------

def common_questions():
    import yaml  # noqa: PLC0415

    path = skill_root() / "standards" / "common-questions.yaml"
    return list((yaml.safe_load(path.read_text("utf-8")) or {}).get("questions") or [])


def check_common(result, questions):
    asked = {q.casefold(): q for q in questions}
    kept = []
    answers = result.get("answers") if isinstance(result, dict) else None
    for item in answers if isinstance(answers, list) else []:
        if not isinstance(item, dict):
            continue
        question = asked.get(str(item.get("question") or "").strip().casefold())
        answer = str(item.get("answer") or "").strip()
        if not question or not answer or len(answer) > 40 or not str(item.get("evidence") or "").strip():
            continue
        if not re.fullmatch(r"Yes|No|\d{1,2}", answer):
            continue
        kept.append({"question": question, "answer": answer, "evidence": str(item["evidence"])[:160]})
    return kept


def answer_common(folder=None):
    """Answer the common form questions from the confirmed facts; saved as 'from your documents'
    in the answer bank, never over an answer already there."""
    from .. import screening  # noqa: PLC0415
    from ..writer import strategy  # noqa: PLC0415

    folder = _folder(folder)

    data = strategy.payload(folder)  # confirmed facts and goals only
    questions = common_questions()
    schema = {"type": "object", "properties": {"answers": {}}}
    kept, by = _ask(folder, "common_answers", {"questions": questions, "facts": data["facts"],
                                               "goals": data["goals"]},
                    lambda r: check_common(r, questions), schema)
    bank = screening.load_bank(folder)
    added = 0
    for item in kept:
        key = screening.input_key(item["question"])
        if key in bank:
            continue
        bank[key] = {"value": item["answer"], "source": "documents", "asked": item["question"],
                     "evidence": item["evidence"]}
        added += 1
    if added:
        screening.save_bank(folder, bank)
    _save(folder, "common-answers.json", {"answered": len(kept), "added": added, "by": by,
                                          "at": time.strftime("%Y-%m-%dT%H:%M:%S")})
    return {"answered": len(kept), "added": added}


if __name__ == "__main__":
    import sys

    jobs = {"details": read_details, "salary": estimate_salary, "common": answer_common}
    try:
        options = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
        print(json.dumps(jobs[sys.argv[1]](**options)))
    except (ValueError, hosts.HostError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(2)
