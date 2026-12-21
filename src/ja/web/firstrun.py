"""First-run setup inside Visaly: the same steps as `ja setup`, for a person who opens the app and
has never used a terminal. Works the same on a Mac and on a Windows PC.

Steps, each skipped once done:
1. who you are (name, email): makes the candidate's private folder and remembers it;
2. your documents (CVs, letters, certificates): uploaded through /api/documents;
3. your answers and goals (languages, countries, roles, sponsorship, notice, salary);
4. your writer: Codex or Claude (your own plan, signed in once in a terminal), or neither;
5. your profile: built from the documents by the writer, shown to you, confirmed by you;
6. automatic sending: your consent, or review first.
Reading replies (an app password the candidate stores themselves) is offered after setup on
the Replies page; Visaly never asks for a password.
"""

import hashlib
import json
import re
import threading
import time
import unicodedata
from pathlib import Path

from .. import hosts, keystore, mail, onboard, policy, workflow
from ..db import candidate_root, data_root, transaction
from ..inputs import language_levels
from ..values import TRANSLITERATE
from . import state

FAMILIES = ("project_delivery", "business_development_sales")
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_build = {"state": "idle", "error": None, "stage": None, "started": None,
          "host": None, "attempt": None, "documents": None,
          "started_mono": None, "stage_started_mono": None,
          "heartbeat_mono": None, "generation": 0}
_cancel = threading.Event()
_lock = threading.Lock()


def slug(name):
    """'José Núñez' -> 'jose-nunez': the candidate's folder name.

    Ł/Ø/Æ/Œ/Đ/Þ/Ð transliterate rather than vanish. A name with no
    Latin letters at all gets a hash suffix, so two different such
    candidates never collide on one shared "candidate" folder."""
    text = str(name or "").casefold().translate(TRANSLITERATE)
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    value = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")[:48].strip("-")
    if value:
        return value
    digest = hashlib.sha256(str(name or "").strip().encode("utf-8")).hexdigest()[:8]
    return f"candidate-{digest}"


def current():
    marker = data_root() / ".current"
    try:
        name = marker.read_text("utf-8").strip()
        folder = candidate_root(name)
    except (OSError, ValueError):
        return None, None
    return name, folder


def writers():
    """Which writers this computer has. Codex and Claude run on the candidate's own plan."""
    found = hosts.available()
    return {"codex": found.get("codex", False), "claude": found.get("claude", False)}


def writer_details():
    """Each writer in full for the set-up and Settings pages: found, where, signed in; and the
    local backup writer's state. The guide on the page follows from these."""
    from . import localmodel  # noqa: PLC0415

    out = {}
    for name, item in hosts.writer_status().items():
        path = item.get("path")
        # Copyable sign-in command from the exact discovered path,
        # shell-quoted for this system (Bit 75): no quoted ~, no
        # PowerShell syntax on a Mac, login argument included.
        if path and item.get("bundled"):
            command = (f'& "{path}"' if keystore.windows() else f'"{path}"')
            command += " login" if name == "codex" else ""
        else:
            command = "codex login" if name == "codex" else "claude"
        health = hosts.probe_cached(name) if path else (
            False, "VIS-WRITER-START", f"{name} is not installed.", "")
        out[name] = {k: v for k, v in item.items() if k != "path"} | {
            "where": _where(path), "sign_in_command": command,
            "health_ok": health[0], "health_code": health[1],
            "health_words": health[2], "version": health[3]}
    try:
        out["local"] = localmodel.status()
    except Exception:  # noqa: BLE001 - never stops the page from showing
        out["local"] = {"state": "needs_app"}
    return out


def _where(path):
    if not path:
        return None
    home = str(Path.home())
    return path.replace(home, "~", 1) if path.startswith(home) else path


def chosen_writer(folder):
    """The writer a build will use: chosen + signed in first, then the
    other signed-in writer (Bit 70). A local choice falls back to a
    ready cloud writer for the profile build rather than dead-ending
    setup; the local model still serves its own tasks."""
    return hosts.preferred_writer(policy.load(folder).get("writer"))


def build_status():
    """Cheap profile-build truth for the waiting screen (Bit 76).

    The full /setup status probes writers and readiness; the clock
    must never wait on that. Elapsed is monotonic (wall-clock changes
    cannot freeze or rewind it), stage age and heartbeat age let the
    page name a stall plainly instead of showing 0:00 for ever."""
    now = time.monotonic()
    with _lock:
        build = dict(_build)
    running = build.get("state") == "running"
    def age(key):
        value = build.get(key)
        return round(now - value) if running and value else None
    heartbeat_age = age("heartbeat_mono")
    return {k: v for k, v in build.items()
            if not k.endswith("_mono") and k != "generation"} | {
        "elapsed": age("started_mono"),
        "stage_elapsed": age("stage_started_mono"),
        "heartbeat_age": heartbeat_age,
        "stale": bool(running and heartbeat_age is not None
                      and heartbeat_age > 15)}


def status():
    candidate, folder = current()
    from .handoff import EXTENSION_BUILD
    out = {"server_build": EXTENSION_BUILD, "system": "windows" if keystore.windows() else "mac" if mail.mailapp_available()
           else "other", "writers": writers(), "writer_details": writer_details(),
           "build": build_status(),
           "writer": None}
    if not folder:
        return {**out, "started": False, "done": False, "step": "start"}
    checks = onboard.readiness(folder)["checks"]
    data = policy.load(folder)
    out["writer"] = data.get("writer")
    # a candidate set up earlier with `ja setup` or an agent is not asked again
    setup = data.get("setup")
    setup = setup if isinstance(setup, dict) else {}
    wizard = bool(setup.get("wizard"))
    # Resume order matches the screens: documents, then the writer who
    # reads them, then profile; goals/answers never block that path.
    steps = {
        "documents": checks["documents_ingested"],
        "writer": not wizard or data.get("writer") in writers() and chosen_writer(folder) is not None
        or data.get("writer") == "local" and out["writer_details"]["local"].get("state") == "ready",
        "profile": checks["profile_confirmed"],
        "answers": checks["answers_recorded"],
        # what Visaly knows (writer/kb.yaml): organised from the documents, checked by the candidate
        # confirmed once in set-up; a later change is confirmed from the banner, not set-up again
        "knowledge": not wizard or knowledge_state(folder) == "confirmed" or
        (folder / "writer" / "kb-confirmed-items.json").is_file(),
        "sending": not wizard or bool(setup.get("sending_decided")) or
        policy.auto_submit_enabled(folder),
    }
    step = next((name for name, done in steps.items() if not done), None)
    return {**out, "started": True, "candidate": candidate, "steps": steps, "step": step,
            "done": step is None, "skipped": bool(setup.get("skipped")) and step is not None,
            "missing": apply_gap(folder), "answers": _answers(folder), "draft": draft(folder),
            "consent_text": policy.CONSENT_TEXT, "knowledge": knowledge_state(folder), **_filling(folder)}


def _filling(folder):
    """What set-up can fill for the candidate: details read from their documents, the market
    salary for their roles, how those AI jobs went, and every country Visaly can search."""
    from . import autofill, places  # noqa: PLC0415

    try:
        jobs = autofill.job_state()
    except Exception:  # noqa: BLE001 - no database yet: nothing has run
        jobs = {}
    return {"details": autofill.details(folder), "salary": autofill.salary(folder), "fill": jobs,
            "countries": sorted(places.COUNTRY_NAMES.items(), key=lambda item: item[1])}


GAP_WORDS = {
    "documents_ingested": "your documents (at least your CV)",
    "answers_recorded": "your goals and answers (countries, roles, sponsorship, notice, salary)",
    "profile_confirmed": "your profile, built from your documents and checked by you",
    "knowledge_confirmed": "what Visaly knows about you, checked and confirmed (Documents page)",
}


def knowledge_state(folder):
    """'missing' (never organised), 'unconfirmed' (organised, or changed since the candidate last
    confirmed it) or 'confirmed'. Every CV and letter is written only from a confirmed one."""
    path = folder / "writer" / "kb.yaml"
    if not path.is_file() or path.is_symlink():
        return "missing"
    try:
        from ..writer import kb as kbmod  # noqa: PLC0415

        kb = kbmod.load_capped(path)  # 5 MB + anchor-expansion cap
    except Exception:  # noqa: BLE001 - corrupt kb.yaml is "not organised", never a crash
        return "missing"
    if not isinstance(kb, dict):
        return "missing"
    stamp = kb.get("confirmed")
    if not isinstance(stamp, dict) or not stamp.get("digest"):
        return "unconfirmed"
    from ..writer import kb as kbmod  # noqa: PLC0415

    return "confirmed" if stamp["digest"] == kbmod.content_digest(kb) else "unconfirmed"


def apply_gap(folder):
    """What the candidate still has to give before Visaly may prepare or send an application:
    searching for jobs needs none of it. Empty when everything is there."""
    try:
        checks = onboard.readiness(folder)["checks"]
    except (ValueError, OSError):
        return list(GAP_WORDS.values())
    checks["knowledge_confirmed"] = knowledge_state(folder) == "confirmed"
    return [words for key, words in GAP_WORDS.items() if not checks.get(key)]


def skip():
    """Look around first: the app opens without the remaining set-up steps. Searching works;
    preparing and sending applications waits until set-up is finished."""
    _, folder = current()
    if not folder:
        raise ValueError("Write your name and email first: they make your private folder.")
    data = policy.load(folder)
    if not isinstance(data.get("setup"), dict):
        data["setup"] = {}
    data["setup"]["skipped"] = True
    policy.save(folder, data)
    return status()


def resume():
    """Back to the set-up steps from the app."""
    _, folder = current()
    if folder:
        data = policy.load(folder)
        if not isinstance(data.get("setup"), dict):
            data["setup"] = {}
        data["setup"]["skipped"] = False
        policy.save(folder, data)
    return status()


def _known_email(folder):
    for path in (folder / "onboarding" / "setup-answers.json",
                 folder / "onboarding" / "sources" / "onboarding-answers.json",
                 folder / "answers.json"):
        try:
            data = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("email"), str) \
                and data["email"].strip():
            return data["email"].strip().casefold()
    return None


def _candidate_for(name, email):
    """The folder for this person: their own again when the email matches,
    a fresh numbered folder when someone with the same name (same slug)
    but a different email already has that folder — two people must never
    be merged into one candidate's documents and answers."""
    base = slug(name)
    for counter in range(1, 1000):
        candidate = base if counter == 1 else f"{base}-{counter}"
        try:
            folder = candidate_root(candidate)
        except ValueError:
            return candidate, candidate_root(candidate, create=True)
        known = _known_email(folder)
        if known is None or known == email.casefold():
            return candidate, folder
    raise ValueError("Too many candidates with that name on this computer.")


def start(name, email):
    name, email = str(name or "").strip(), str(email or "").strip()
    if not 2 <= len(name) <= 100:
        raise ValueError("Write your full name as it is on your CV.")
    if not EMAIL.fullmatch(email):
        raise ValueError("Write the email address you apply with.")
    candidate, folder = _candidate_for(name, email)
    with transaction(folder, create=True):
        pass  # creates the private database
    from .. import formdb  # noqa: PLC0415 - bundled form database (Bit 33)
    formdb.ensure_current(folder)
    onboard.workspace(folder)
    draft_answers = folder / "onboarding" / "setup-answers.json"
    try:
        existing = json.loads(draft_answers.read_text("utf-8"))
        if not isinstance(existing, dict):
            existing = {}
    except (OSError, ValueError):
        existing = {}
    # Re-saving updates name/email: details must never look untaken.
    _write(draft_answers, {**existing, "name": name, "email": email})
    data = policy.load(folder)
    if not data.get("setup") and not onboard.readiness(folder)["checks"]["profile_confirmed"]:
        data["setup"] = {"wizard": True, "started_at": state.now()}
        policy.save(folder, data)
    (data_root() / ".current").write_text(candidate, "utf-8")
    return status()


def _write(path, value):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), "utf-8")
    path.chmod(0o600)


def set_places(folder, places):
    """The candidate's preferred places (cities, or a region such as Scotland), changed on
    their own: the job search checks employers there first. Nothing else in the goals moves."""
    places = list(dict.fromkeys(
        str(p).strip()[:60] for p in places if isinstance(p, str) and p.strip()))[:20] \
        if isinstance(places, (list, tuple)) else []
    for path in (onboard.workspace(folder) / onboard.ANSWERS_FILE,
                 folder / "onboarding" / "setup-answers.json"):
        try:
            data = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        data["target_cities"] = places
        _write(path, data)
    data = policy.load(folder)
    if not isinstance(data.get("targets"), dict):
        data["targets"] = {}
    data["targets"]["cities"] = places
    policy.save(folder, data)
    return places


def set_countries(folder, countries):
    """The countries the candidate wants to work in, in their order: the job search, the board
    lookup and the dashboard follow them. Only countries Visaly has standards for are kept."""
    from .. import places  # noqa: PLC0415

    known = places.COUNTRY_NAMES
    countries = list(dict.fromkeys(
        str(c).strip().upper() for c in countries if isinstance(c, str))) \
        if isinstance(countries, (list, tuple)) else []
    countries = [c for c in countries if c in known]
    if not countries:
        raise ValueError("Pick at least one country you want to work in.")
    for path in (onboard.workspace(folder) / onboard.ANSWERS_FILE,
                 folder / "onboarding" / "setup-answers.json"):
        try:
            data = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        data["target_countries"] = countries
        _write(path, data)
    data = policy.load(folder)
    for section in ("dashboard", "discovery"):
        if not isinstance(data.get(section), dict):
            data[section] = {}
        data[section]["countries"] = countries
    if isinstance(data.get("targets"), dict):  # the goals stay in step with the search
        data["targets"]["countries"] = countries
    policy.save(folder, data)
    return countries


def _answers(folder):
    for path in (onboard.workspace(folder) / onboard.ANSWERS_FILE,
                 folder / "onboarding" / "setup-answers.json"):
        try:
            data = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            return data
    return {}


def _list(value):
    """A list of short strings from form input, whatever shape arrived:
    a number/dict/nested list is no list at all, never a crash."""
    if isinstance(value, str):
        value = re.split(r"[,\n]", value)
    if not isinstance(value, (list, tuple)):
        return []
    return [v.strip()[:100] for v in value
            if isinstance(v, str) and v.strip()][:50]


def answers(body):
    """The questionnaire of `ja setup`, from the form. Saved as the candidate's own answers."""
    _, folder = current()
    if not folder:
        raise ValueError("Start with your name and email.")
    if not isinstance(body, dict):
        raise ValueError("Start with your name and email.")
    known = _answers(folder)
    languages = {}
    raw_languages = body.get("languages")
    for item in (raw_languages if isinstance(raw_languages, list) else [])[:30]:
        if not isinstance(item, dict):
            continue
        code = str(item.get("code", "")).strip().lower()
        level = str(item.get("level", "")).strip().upper()
        if code and level:
            languages[code] = level
    if not languages:
        raise ValueError("Add at least one language with its level (A1 to C2).")
    try:
        language_levels(languages, "Languages")
    except (TypeError, ValueError) as error:
        raise ValueError("Add at least one language with its level (A1 to C2).") from error
    countries = [c.upper() for c in _list(body.get("target_countries"))]
    if not countries:
        raise ValueError("Pick at least one country you want to work in.")
    families = [f for f in _list(body.get("role_families")) if f in FAMILIES]
    if not families:
        raise ValueError("Pick the kind of roles you want.")
    city = str(body.get("city") or "").strip()[:100] \
        if isinstance(body.get("city"), str) else ""
    if not city:
        raise ValueError("Write the city you live in now.")
    countries = [c for c in dict.fromkeys(countries)
                 if re.fullmatch(r"[A-Z]{2}", c)][:30]
    if not countries:
        raise ValueError("Pick at least one country you want to work in.")
    result = {
        "name": ((known.get("name") if isinstance(known.get("name"), str) else "")
                 or str(body.get("name") or "").strip())[:100],
        "email": ((known.get("email") if isinstance(known.get("email"), str) else "")
                  or str(body.get("email") or "").strip())[:200],
        "phone": str(body.get("phone") or "").strip()[:40]
        if isinstance(body.get("phone"), (str, int)) else "",
        "city": city,
        "linkedin": str(body.get("linkedin") or "").strip()[:300]
        if isinstance(body.get("linkedin"), str) else "",
        "languages": languages,
        "target_countries": countries,
        "target_cities": _list(body.get("target_cities")),
        "role_families": families,
        # only an explicit boolean counts; anything else keeps the safe side
        "needs_sponsorship": {"default": body.get("needs_sponsorship")
                              if isinstance(body.get("needs_sponsorship"), bool) else True},
        "willing_to_relocate": body.get("willing_to_relocate")
        if isinstance(body.get("willing_to_relocate"), bool) else True,
        "notice_period": (str(body.get("notice_period") or "1 month").strip()[:60]
                          if isinstance(body.get("notice_period"), str)
                          else "1 month"),
        # privacy notices are accepted only when the candidate said so
        "accept_privacy_notices": body.get("accept_privacy_notices") is True,
        "sensitive_answers": {k: "Prefer not to say" for k in ("gender", "ethnicity", "disability")},
    }
    if body.get("earliest_start"):
        start = str(body["earliest_start"]).strip() \
            if isinstance(body["earliest_start"], str) else ""
        try:
            from datetime import date as _date  # noqa: PLC0415

            parsed = _date.fromisoformat(start)
        except ValueError:
            raise ValueError(
                "Write your earliest start date like 2027-02-01.") from None
        if parsed.isoformat() != start:
            raise ValueError("Write your earliest start date like 2027-02-01.")
        result["earliest_start"] = start
    floor = body.get("salary_floor")
    if floor is None:
        floor = {}
    if isinstance(floor, dict) and "amount" in floor:  # the older form: one currency
        floor = {str(floor.get("currency") or "EUR"): floor.get("amount")}
    def salary_amount(amount):
        # ASCII digits only: "²".isdigit() is True but int() crashes on
        # it; a huge digit string is capped, never converted blindly.
        # A fractional amount is refused, never silently rounded.
        if isinstance(amount, bool):
            return None
        if isinstance(amount, int):
            return amount if 0 < amount <= 100_000_000 else None
        if isinstance(amount, float):
            return int(amount) if amount.is_integer() \
                and 0 < amount <= 100_000_000 else None
        text = str(amount).replace(",", "").strip() if isinstance(amount, str) else ""
        if not re.fullmatch(r"[0-9]{1,9}", text):
            return None
        value = int(text)
        return value if 0 < value <= 100_000_000 else None

    # F2 (bit82): an invalid salary floor is a plain error, never a
    # silent keep of the old value. Nothing is saved on refusal.
    if not isinstance(floor, dict):
        raise ValueError(
            "Write your lowest salary as a whole number, like 55000.")
    amounts = {}
    for currency, amount in floor.items():
        value = salary_amount(amount)
        if not re.fullmatch(r"[A-Za-z]{3}", str(currency)) or not value:
            raise ValueError(
                "Write your lowest salary as a whole number above zero, "
                "like 55000. That salary was not saved.")
        amounts[str(currency).upper()] = value
    if amounts:
        result["salary_floor"] = amounts
    path = folder / "onboarding" / "setup-answers.json"
    _write(path, result)
    onboard.record_answers(folder, path)
    from . import autofill, fresh  # noqa: PLC0415

    fresh.save(folder, countries=countries)  # the job search covers the countries they chose
    autofill.apply_standing(folder)  # standing form answers from these goals and the documents
    return status()


def build_profile(*, runner=threading.Thread, invoker=None):
    """Ask the writer to draft the profile from the documents (one call, a minute or two)."""
    _, folder = current()
    if not folder:
        raise ValueError("Start with your name and email.")
    host = chosen_writer(folder)
    if not host:
        raise ValueError("Install Codex or Claude and sign in to it first (see the writer step).")
    with _lock:
        if _build["state"] == "running":
            return status()
        _cancel.clear()
        now = time.monotonic()
        _build.update(state="running", error=None, stage="reading-documents",
                      started=time.time(), host=host, attempt=None,
                      documents=None, started_mono=now,
                      stage_started_mono=now, heartbeat_mono=now,
                      generation=_build.get("generation", 0) + 1)
        generation = _build["generation"]

    def progress(stage, **detail):
        with _lock:
            if _build["state"] == "running":
                now = time.monotonic()
                if stage != _build.get("stage"):
                    _build["stage_started_mono"] = now
                _build.update(stage=stage, heartbeat_mono=now,
                              attempt=detail.get("attempt", _build.get("attempt")),
                              documents=detail.get("documents", _build.get("documents")))

    def heartbeat():
        # Proves the server/build thread is alive while one writer
        # call blocks for minutes; the page compares heartbeat age
        # with stage age to tell "writer thinking" from "stalled".
        while True:
            time.sleep(2)
            with _lock:
                if (_build["state"] != "running"
                        or _build.get("generation") != generation):
                    return
                _build["heartbeat_mono"] = time.monotonic()

    def work():
        try:
            kwargs = {"invoker": invoker} if invoker else {}
            staged = onboard.compile_and_stage(
                folder, host=host, progress=progress,
                cancelled=_cancel.is_set, **kwargs)
            if _cancel.is_set():
                _build.update(state="error", stage=None,
                              error="Profile building was cancelled. "
                                    "Nothing was changed — build again when ready.")
                return
            _write(folder / "onboarding" / "staged.json", {"digest": staged["digest"]})
            _build.update(state="done", error=staged.get("notice"), stage=None)
        except Exception as error:  # noqa: BLE001 - shown to the candidate, who can try again
            _build.update(state="error", stage=None, error=_plain(error))

    try:
        threading.Thread(target=heartbeat, daemon=True).start()
        runner(target=work, daemon=True).start()
    except Exception as error:  # noqa: BLE001 - thread could not start:
        with _lock:  # never leave the build claiming "running" for ever
            _build.update(state="error", error=_plain(error))
    return status()


def cancel_build():
    """Cancel (Bit 71): mark cancelling and keep state running until
    the worker actually stops, so a second build can never race the
    first one's draft/staged writes. The worker discards its result;
    the screen shows Stopping… with the clock, then Try again."""
    _cancel.set()
    with _lock:
        if _build["state"] == "running":
            _build.update(stage="cancelling",
                          stage_started_mono=time.monotonic(),
                          heartbeat_mono=time.monotonic())
    return status()


def mark_profile_built():
    """A draft now exists (writer or manual): any earlier build error is
    history and must not sit beside the new draft (Bit 59)."""
    with _lock:
        _build.update(state="done", error=None)


def _plain(error):
    text = str(error)
    # defence in depth (Bit 59): a machine code must never reach the screen
    if text.startswith("TASK_FAILED:"):
        text = text.split(":", 2)[-1].strip()
    if isinstance(error, (hosts.HostError, hosts.HostLimit)):
        code, words = hosts.classify_error(error)
        return f"{words} ({code})"
    return text[:400] or "The profile could not be built. Try again."


def draft(folder):
    """The profile the writer drafted, in a form a person can check, or None."""
    try:
        digest = json.loads((folder / "onboarding" / "staged.json").read_text("utf-8"))["digest"]
        profile = json.loads((folder / "confirm" / f"{digest}.json").read_text("utf-8"))
    except (OSError, ValueError, KeyError):
        return None
    if not isinstance(profile, dict):
        return None
    evidence = profile.get("evidence") or {}
    evidence = list(evidence.values()) if isinstance(evidence, dict) else \
        evidence if isinstance(evidence, list) else []
    evidence = [e for e in evidence if isinstance(e, dict)]
    roles = {e["id"]: e for e in evidence if e.get("type") == "role" and e.get("id")}
    return {
        "digest": digest,
        "name": profile.get("name"),
        "city": profile.get("city"),
        "languages": profile.get("languages", {}),
        "roles": [{"title": r.get("title"), "company": r.get("company"), "start": r.get("start"),
                   "end": r.get("end"),
                   "achievements": [a.get("bullet") or a.get("description")
                                    for a in evidence
                                    if a.get("parent_id") == r["id"]][:6]}
                  for r in roles.values()],
        "other": [e.get("description") for e in evidence
                  if e.get("type") not in ("role", "achievement")][:12],
        "titles": [t for p in (profile.get("positionings")
                               if isinstance(profile.get("positionings"), list) else [])
                   for t in (p.get("titles", []) if isinstance(p, dict)
                             and isinstance(p.get("titles"), list) else [p])
                   if isinstance(t, str)][:8],
    }


def confirm(digest):
    _, folder = current()
    if not folder:
        raise ValueError("Start with your name and email.")
    shown = draft(folder)
    if not shown or shown["digest"] != digest:
        raise ValueError("The profile changed since it was shown. Look at it again.")
    with transaction(folder) as connection:
        workflow.confirm(connection, digest)
    start_knowledge(folder)
    return status()


def start_knowledge(folder=None):
    """Organise the documents into what Visaly knows (one strong-model call, a few minutes),
    unless that is done or already under way."""
    folder = folder or current()[1]
    if knowledge_state(folder) != "missing":
        return None
    from . import tasks  # noqa: PLC0415

    try:
        return tasks.add("kb", "knowledge-base")
    except Exception:  # noqa: BLE001 - no task queue (a test, the command line): the page starts it
        return None


def sending(auto):
    _, folder = current()
    if not folder:
        raise ValueError("Start with your name and email.")
    if auto is True:  # only an explicit True is consent to send automatically
        policy.set_submission(folder, "auto", consent=True)
    elif auto is False:
        policy.set_submission(folder, "review")
    else:
        raise ValueError("Choose automatic sending or review first.")
    data = policy.load(folder)
    if not isinstance(data.get("setup"), dict):
        data["setup"] = {}
    data["setup"]["sending_decided"] = state.now()
    policy.save(folder, data)
    return status()
