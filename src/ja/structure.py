"""The learning database: form structure only, opt-in sharing (Bit 9).

Every form Visaly fills can teach the worker *structure*: this wording (kept
only as a hash, never its words) is that question kind, this control kit is
operated by these driver steps, this host needs that trait.  No answer, no
candidate value, no prose, no screenshot, no URL (host only, and only where
the lesson is per-site) is ever stored here.

Local first, on the candidate's own computer (`structure_learning` in
`profile.db`).  Sharing is off by default and file-based: the candidate
turns it on, previews exactly what would leave, exports a pack file
themselves, and imports a pack file themselves.  Nothing is uploaded, there
is no server, and imported knowledge starts at lower confidence, never
overrides the candidate's own verified learning, and is quarantined on its
first local failure until it has proved itself here.

Confidence decays with time since last verified (half-life a year), success
reinforces it, failure cuts it, and two failures in a row quarantine an
entry (one, for imported knowledge not yet verified on this computer) —
the same discipline as operator recipes (Bit 3) and vision kits (Bit 8).
Sensitive question kinds (diversity, legal, salary, work authorisation,
other-person, robot checks) are never learned, shared or applied from here.
"""

import hashlib
import json
import re
import sqlite3
from datetime import UTC, date, datetime

from . import policy
from .db import transaction
from .portal import input_key

PACK_FORMAT = "visaly-structure-pack"
PACK_VERSION = 1
MAX_PACK_BYTES = 2_000_000
MAX_ENTRIES = 2000
USE_THRESHOLD = 0.55
HALF_LIFE_DAYS = 365.0
OWN_CONFIDENCE = 0.8
IMPORTED_CONFIDENCE = 0.65

# Question kinds structure learning may map a wording to.  Everything
# sensitive, legal, essay or consent-shaped is absent on purpose: those are
# never learned, never shared, never applied from learned structure.
SAFE_CATEGORIES = {
    "first_name", "last_name", "full_name", "email", "phone", "linkedin",
    "website", "location", "located_in", "relocation", "previous", "office",
    "notice", "start_date", "total_years", "source", "current_company",
    "current_title", "education_level", "school", "field_of_study",
    "graduation_year", "language_level", "languages", "address",
    "country_of_residence", "over_18", "travel", "driving_licence",
    "shifts", "full_time", "currently_employed", "referral",
}
CONTROL_KINDS = {"text", "textarea", "select", "combobox", "radio",
                 "checkbox", "number", "date", "file", "tel", "email", "url"}
TRAITS = {"upload_wait", "account_confirmed", "walker_blocked"}
# Traits that may travel in a shared pack. account_confirmed is the
# candidate's own judgement about a shared/family account on a host
# (Bit 13): personal, never exported, never imported.
SHAREABLE_TRAITS = {"upload_wait"}
VERBS = {"click", "type", "select_option", "toggle", "wait_for", "verify_value"}

# A label that must never be structure-learned or structure-answered, even if
# a poisoned pack claims a mapping for its hash.
NEVER_LABEL = re.compile(
    r"password|passcode|\bpin\b|\botp\b|one.time|verification code|security code|"
    r"captcha|robot|\bbot\b|human or|sign.?in|log.?in|gender|\bsex\b|pronoun|ethnic|"
    r"\brace\b|disab|veteran|sexual orientation|religio|date of birth|marital|"
    r"visa|sponsor|work permit|right to work|authori[sz]|citizen|nationalit|"
    r"salary|compensation|remuneration|\bwage\b|criminal|convict|legal|declaration|"
    r"signature|privacy|gdpr|consent|referee|emergency|next of kin|guardian|spouse",
    re.IGNORECASE)
# Anything that looks like personal data or a secret in a shared string.
LEAK = re.compile(
    r"[\w.+-]+@[\w-]+\.[\w.]+"          # an email address
    r"|https?://|www\."                  # a URL
    r"|\b\d{7,}\b"                       # a long number (phone, account, id)
    r"|\b[A-Za-z0-9_-]{32,}\b"           # a token-shaped string
    r"|[?&][\w-]+=",                     # a query string
    re.IGNORECASE)
HOST_RE = re.compile(
    r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$")
FINGERPRINT_RE = re.compile(r"^[0-9a-f]{16,32}$")


def _today(now=None):
    return (now or datetime.now(UTC)).date()


def wording_fingerprint(label):
    """A question's wording as a hash: recognisable, never readable."""
    return hashlib.sha256(input_key(str(label or "")).encode("utf-8")).hexdigest()[:32]


def valid_host(host):
    host = str(host or "").strip().lower()
    if not host or len(host) > 120 or not HOST_RE.match(host):
        return ""
    if re.fullmatch(r"\d+\.\d+\.\d+\.\d+", host):  # an address, not a site name
        return ""
    return host


def effective_confidence(entry, now=None):
    """Confidence after time decay since last verified.  Future dates (clock
    skew, a pack from a machine whose clock is wrong) decay not at all."""
    confidence = float(entry.get("confidence") or 0)
    verified = entry.get("last_verified")
    if not verified:
        return confidence
    try:
        when = date.fromisoformat(str(verified)[:10])
    except ValueError:
        return 0.0
    age = max(0, (_today(now) - when).days)
    return confidence * 0.5 ** (age / HALF_LIFE_DAYS)


def _usable(entry, now=None):
    return (not entry.get("quarantined")
            and effective_confidence(entry, now) >= USE_THRESHOLD)


def _entry_key(kind, host, fingerprint):
    scope = host if kind in ("question_kind", "host_trait") else ""
    return hashlib.sha256(f"{kind}|{scope}|{fingerprint}".encode()).hexdigest()[:32]


def _rows(folder, sql, args=()):
    if not folder:
        return []
    try:
        with transaction(folder) as connection:
            return [dict(row) for row in connection.execute(sql, args).fetchall()]
    except (ValueError, OSError, TypeError, sqlite3.Error):
        return []


def _note(folder, *, kind, fingerprint, host="", ats="", category="",
          control_kind="", driver=None, ok=True, now=None, provenance="own"):
    """Record one verified outcome (or one failure) for a structure entry.

    Own learning only; imported entries are reinforced or quarantined by
    local outcomes but keep their provenance (and are never re-exported).
    Returns the entry, or None when the lesson is not one Visaly keeps.
    """
    host = valid_host(host) if host else ""
    if kind == "host_trait" and (not host or fingerprint not in TRAITS):
        return None
    if kind == "question_kind" and category not in SAFE_CATEGORIES:
        return None
    if kind == "kit_driver" and not FINGERPRINT_RE.match(str(fingerprint or "")):
        return None
    if kind == "question_kind" and not FINGERPRINT_RE.match(str(fingerprint or "")):
        return None
    if not folder:
        return None
    driver_json = json.dumps(driver, sort_keys=True) if driver else ""
    key = _entry_key(kind, host, fingerprint)
    day = _today(now).isoformat()
    try:
        with transaction(folder) as connection:
            row = connection.execute(
                "SELECT * FROM structure_learning WHERE entry_key=?", (key,)).fetchone()
            entry = dict(row) if row else None
            if entry is None:
                if not ok or (kind == "kit_driver" and not driver_json):
                    return None  # nothing verified yet teaches nothing
                entry = {"entry_key": key, "kind": kind, "host": host,
                         "ats": ats if re.fullmatch(r"[a-z_]{2,30}", ats or "") else "",
                         "fingerprint": fingerprint, "category": category,
                         "control_kind": control_kind if control_kind in CONTROL_KINDS else "",
                         "driver_json": driver_json, "provenance": provenance,
                         "confidence": OWN_CONFIDENCE, "ok": 0, "failed": 0,
                         "local_ok": 0, "streak": 0, "quarantined": 0,
                         "first_seen": day, "last_seen": day, "last_verified": None}
                connection.execute(
                    "INSERT INTO structure_learning(entry_key, kind, host, ats, fingerprint,"
                    " category, control_kind, driver_json, provenance, confidence, ok, failed,"
                    " local_ok, streak, quarantined, first_seen, last_seen, last_verified)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    tuple(entry[name] for name in (
                        "entry_key", "kind", "host", "ats", "fingerprint", "category",
                        "control_kind", "driver_json", "provenance", "confidence", "ok",
                        "failed", "local_ok", "streak", "quarantined", "first_seen",
                        "last_seen", "last_verified")))
            # A conflicting lesson for the same structure (same wording, other
            # kind; same kit, other steps) is ambiguity, not knowledge: the
            # first verified lesson stands and the conflict counts against it,
            # unless the standing lesson is only imported and this one is ours.
            # M7: a candidate-confirmed lesson is never exportable, and
            # merging it with an own lesson (or noting it again as own)
            # never launders it into an exportable one.
            if provenance == "candidate" or entry["provenance"] == "candidate":
                entry["provenance"] = "candidate"
            conflict = (
                (kind == "question_kind" and entry["category"] != category)
                or (kind == "kit_driver" and driver_json
                    and entry["driver_json"] not in ("", driver_json)))
            if conflict and entry["provenance"] == "imported" and ok:  # own/candidate wins
                entry.update(category=category, driver_json=driver_json,
                             provenance="own", confidence=OWN_CONFIDENCE,
                             quarantined=0, streak=0)
                conflict = False
            if ok and not conflict:
                entry["ok"] += 1
                entry["local_ok"] += 1
                entry["streak"] = 0
                entry["quarantined"] = 0
                entry["confidence"] = min(0.98, float(entry["confidence"]) + 0.05)
                entry["last_verified"] = day
                if driver_json and not entry["driver_json"]:
                    entry["driver_json"] = driver_json
            else:
                entry["failed"] += 1
                entry["streak"] += 1
                entry["confidence"] = max(0.0, float(entry["confidence"]) - 0.2)
                limit = 1 if (entry["provenance"] in ("imported", "bundled")
                              and not entry["local_ok"]) else 2
                if entry["streak"] >= limit:
                    entry["quarantined"] = 1
            entry["last_seen"] = day
            if provenance == "candidate" or entry["provenance"] == "candidate":
                entry["provenance"] = "candidate"
            connection.execute(
                "UPDATE structure_learning SET category=?, driver_json=?, provenance=?,"
                " confidence=?, ok=?, failed=?, local_ok=?, streak=?, quarantined=?,"
                " last_seen=?, last_verified=? WHERE entry_key=?",
                (entry["category"], entry["driver_json"], entry["provenance"],
                 entry["confidence"], entry["ok"], entry["failed"], entry["local_ok"],
                 entry["streak"], entry["quarantined"], entry["last_seen"],
                 entry["last_verified"], key))
            return entry
    except (ValueError, OSError, sqlite3.Error):
        return None


def note_question(folder, label, category, *, control_kind="", host="", ats="",
                  ok=True, now=None):
    """A wording filled (read back) as this kind, or changed/refused."""
    if not input_key(str(label or "")) or NEVER_LABEL.search(str(label or "")):
        return None
    return _note(folder, kind="question_kind",
                 fingerprint=wording_fingerprint(label), host=host, ats=ats,
                 category=category, control_kind=control_kind, ok=ok, now=now)



def confirm_question(folder, label, category, *, control_kind="", host="",
                     now=None):
    """Active learning (Bit 16): the candidate answered a parked question
    whose reading the worker proposed; keep the wording->kind lesson as
    structure only (hash, never words or the answer).  Sensitive kinds
    and wordings are refused by the same guards as all structure learning.
    Candidate-confirmed lessons are never exported in a pack."""
    if not input_key(str(label or "")) or NEVER_LABEL.search(str(label or "")):
        return None
    if category not in SAFE_CATEGORIES:
        return None
    return _note(folder, kind="question_kind",
                 fingerprint=wording_fingerprint(label), host=host,
                 category=category, control_kind=control_kind, ok=True,
                 now=now, provenance="candidate")


def forget_question(folder, label, host=None):
    """Undo one wording lesson (active-learning review/undo)."""
    if not folder or not input_key(str(label or "")):
        return {"forgotten": 0}
    host = valid_host(host) if host else ""
    try:
        with transaction(folder) as connection:
            if host:
                gone = connection.execute(
                    "DELETE FROM structure_learning WHERE kind='question_kind'"
                    " AND fingerprint=? AND host=?",
                    (wording_fingerprint(label), host)).rowcount
            else:
                gone = connection.execute(
                    "DELETE FROM structure_learning WHERE kind='question_kind'"
                    " AND fingerprint=?",
                    (wording_fingerprint(label),)).rowcount
    except (ValueError, OSError, sqlite3.Error):
        return {"forgotten": 0}
    return {"forgotten": gone}


def clean_driver(driver):
    """Driver steps safe to keep/share, or None.  Fixed verbs, bounded
    indices, and the answer is always the placeholder ANSWER — a step that
    names a choice in words stays a local recipe, never structure."""
    if not isinstance(driver, list) or not 1 <= len(driver) <= 6:
        return None
    steps = []
    for step in driver:
        if not isinstance(step, dict) or set(step) - {"do", "index", "option", "text"}:
            return None
        verb, index = step.get("do"), step.get("index")
        if verb not in VERBS or not isinstance(index, int) or isinstance(index, bool) \
                or not 0 <= index <= 39:
            return None
        out = {"do": verb, "index": index}
        if verb == "type":
            if step.get("text") != "ANSWER":
                return None
            out["text"] = "ANSWER"
        if verb == "select_option":
            if step.get("option") != "ANSWER":
                return None
            out["option"] = "ANSWER"
        steps.append(out)
    if not any(step["do"] in ("click", "type", "select_option", "toggle")
               for step in steps):
        return None
    return steps


def note_kit(folder, kit, driver=None, *, host="", ok=True, now=None):
    steps = clean_driver(driver) if driver else None
    if ok and driver and steps is None:
        return None  # worded steps are a local recipe, not structure
    return _note(folder, kind="kit_driver", fingerprint=str(kit or ""),
                 host=host, driver=steps, ok=ok, now=now)


def note_trait(folder, host, trait, *, ok=True, now=None):
    return _note(folder, kind="host_trait", fingerprint=str(trait or ""),
                 host=host, ok=ok, now=now)


# ------------------------------------------------------------------ using it

def question_category(folder, label, *, host="", now=None):
    """The kind learned structure says this wording is, or None.

    Consulted only after the worker's own rules and paraphrase matcher have
    had their turn, before the AI.  This host's lesson first, then our own,
    then imported; conflicting kinds with no host lesson are ambiguous and
    teach nothing.  Sensitive wordings are refused whatever a pack claimed.
    """
    if not input_key(str(label or "")) or NEVER_LABEL.search(str(label or "")):
        return None
    host = valid_host(host) if host else ""
    rows = [row for row in _rows(
        folder, "SELECT * FROM structure_learning WHERE kind='question_kind'"
                " AND fingerprint=?", (wording_fingerprint(label),))
        if row["category"] in SAFE_CATEGORIES and _usable(row, now)]
    if not rows:
        return None
    here = [row for row in rows if host and row["host"] == host]
    if here:
        rows = here
    elif len({row["category"] for row in rows}) > 1:
        return None
    rows.sort(key=lambda row: (row["provenance"] != "own",
                               -effective_confidence(row, now)))
    return rows[0]["category"]


def kit_drivers(folder, now=None):
    """kit -> {"steps"} from learned structure (imported fills the gaps;
    the candidate's own recipes are merged over this by the caller)."""
    out = {}
    rows = _rows(folder, "SELECT * FROM structure_learning WHERE kind='kit_driver'")
    rows.sort(key=lambda row: row["provenance"] != "own")
    for row in reversed(rows):  # own last, so own wins
        if not _usable(row, now) or not row["driver_json"]:
            continue
        try:
            steps = clean_driver(json.loads(row["driver_json"]))
        except ValueError:
            steps = None
        if steps:
            out[row["fingerprint"]] = {"steps": steps}
    return out


def has_trait(folder, host, trait="upload_wait", now=None):
    """A trait in force: known, not quarantined, confidence not decayed
    away (M6) — the same reading traits() gives."""
    host = valid_host(host) if host else ""
    return bool(host and any(
        _usable(row, now) for row in _rows(
            folder, "SELECT * FROM structure_learning WHERE kind='host_trait'"
                    " AND host=? AND fingerprint=?", (host, trait))))


def trait_known(folder, host, trait="upload_wait"):
    """A trait lesson exists at all, quarantined or not: re-noting it
    must not revive a quarantined lesson by accident."""
    host = valid_host(host) if host else ""
    return bool(host and _rows(
        folder, "SELECT id FROM structure_learning WHERE kind='host_trait'"
                " AND host=? AND fingerprint=?", (host, trait)))


def traits(folder, host, now=None):
    host = valid_host(host) if host else ""
    if not host:
        return set()
    return {row["fingerprint"] for row in _rows(
        folder, "SELECT * FROM structure_learning WHERE kind='host_trait' AND host=?",
        (host,)) if row["fingerprint"] in TRAITS and _usable(row, now)}


# ------------------------------------------------------------------ candidate control

def summary(folder, now=None):
    """What Visaly has learned about form structure, in plain words."""
    rows = _rows(folder, "SELECT * FROM structure_learning")
    by_kind, hosts = {}, {}
    for row in rows:
        by_kind[row["kind"]] = by_kind.get(row["kind"], 0) + 1
        if row["host"]:
            hosts[row["host"]] = hosts.get(row["host"], 0) + 1
    out = {
        "sharing": sharing_enabled(folder),
        "entries": len(rows),
        "question_kinds": by_kind.get("question_kind", 0),
        "kit_drivers": by_kind.get("kit_driver", 0),
        "host_traits": by_kind.get("host_trait", 0),
        "imported": sum(1 for row in rows if row["provenance"] == "imported"),
        "bundled": sum(1 for row in rows if row["provenance"] == "bundled"),
        "quarantined": sum(1 for row in rows if row["quarantined"]),
        "hosts": [{"host": host, "entries": count}
                  for host, count in sorted(hosts.items())],
    }
    def word(n, one, many):
        return f"{n} {one if n == 1 else many}"
    out["lines"] = [
        (f"Visaly has learned the structure of "
        f"{word(out['entries'], 'form lesson', 'form lessons')} on your computer: "
        f"{word(out['question_kinds'], 'question wording', 'question wordings')}, "
        f"{word(out['kit_drivers'], 'control kit', 'control kits')}, "
        f"{word(out['host_traits'], 'site habit', 'site habits')}. "
         "No answers are kept in this record."),
        "Sharing is " + ("on: you can export or import a structure pack file yourself. "
                         "Nothing is uploaded." if out["sharing"] else
                         "off. Nothing leaves your computer."),
    ]
    if out["quarantined"]:
        out["lines"].append(
            f"{out['quarantined']} stopped working and "
            f"{'is' if out['quarantined'] == 1 else 'are'} no longer used.")
    return out


def forget(folder, host=None):
    """Delete learned structure: one host's, or all of it.  The candidate's
    own answers and profile are never touched by this."""
    if host:
        host = valid_host(host)
        if not host:
            raise ValueError("That is not a site name.")
    else:
        host = ""
    try:
        with transaction(folder) as connection:
            if host:
                gone = connection.execute(
                    "DELETE FROM structure_learning WHERE host=?", (host,)).rowcount
            else:
                gone = connection.execute(
                    "DELETE FROM structure_learning").rowcount
    except (ValueError, OSError, sqlite3.Error) as error:
        raise ValueError("The learning record is unavailable.") from error
    # the per-site recipe file is structure too (start labels, drawn kits)
    if host:
        recipe = folder / "portal_recipes" / f"{host}.json"
        try:
            recipe.unlink()
            gone += 1
        except OSError:
            pass
    return {"forgotten": gone, "host": host or None}


# ------------------------------------------------------------------ sharing (opt-in)

def sharing_enabled(folder):
    if not folder:
        return False
    try:
        return bool(policy.load(folder).get("structure_sharing", {}).get("on"))
    except (ValueError, OSError):
        return False


def set_sharing(folder, on):
    data = policy.load(folder)
    data["structure_sharing"] = {
        "on": bool(on),
        "changed_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    policy.save(folder, data)
    return {"sharing": bool(on)}


def _export_entry(row):
    """One entry as it may leave the computer, or None.  Allowlisted fields
    only; question lessons travel without their host, kit lessons without
    theirs, and only lessons verified here more than once (a kit driver
    once: it read back) and still in use."""
    if row["provenance"] != "own" or row["quarantined"] or not _usable(row):
        return None
    entry = {"kind": row["kind"], "fingerprint": row["fingerprint"],
             "ok": min(int(row["ok"]), 999),
             "last_verified": str(row["last_verified"] or "")[:10]}
    if row["kind"] == "question_kind":
        if row["ok"] < 2 or row["category"] not in SAFE_CATEGORIES:
            return None
        entry["category"] = row["category"]
        if row["control_kind"] in CONTROL_KINDS:
            entry["control"] = row["control_kind"]
    elif row["kind"] == "kit_driver":
        try:
            steps = clean_driver(json.loads(row["driver_json"] or "null"))
        except ValueError:
            steps = None
        if not steps or row["ok"] < 1:
            return None
        entry["driver"] = steps
    elif row["kind"] == "host_trait":
        if row["ok"] < 2 or row["fingerprint"] not in SHAREABLE_TRAITS \
                or not valid_host(row["host"]):
            return None
        entry["host"] = row["host"]
    else:
        return None
    return entry if _clean_entry(entry) else None


def _clean_entry(entry):
    """Strict shape of one pack entry, shared by export and import.  Returns
    the entry normalised, or None when anything is off: extra keys, a label
    or answer smuggled in, a sensitive kind, a malformed host or driver."""
    if not isinstance(entry, dict):
        return None
    kind = entry.get("kind")
    allowed = {"kind", "fingerprint", "ok", "last_verified"}
    if kind == "question_kind":
        allowed |= {"category", "control"}
    elif kind == "kit_driver":
        allowed |= {"driver"}
    elif kind == "host_trait":
        allowed |= {"host"}
    else:
        return None
    if set(entry) - allowed or not {"kind", "fingerprint"} <= set(entry):
        return None
    fingerprint = entry.get("fingerprint")
    if kind == "host_trait":
        if fingerprint not in SHAREABLE_TRAITS:
            return None
    elif not isinstance(fingerprint, str) or not FINGERPRINT_RE.match(fingerprint):
        return None
    ok = entry.get("ok", 1)
    if not isinstance(ok, int) or isinstance(ok, bool) or not 1 <= ok <= 999:
        return None
    verified = str(entry.get("last_verified") or "")[:10]
    if verified:
        try:
            when = date.fromisoformat(verified)
        except ValueError:
            return None
        if when.year < 2020:
            return None
        verified = min(when, _today()).isoformat()  # clock skew clamped
    out = {"kind": kind, "fingerprint": fingerprint, "ok": ok,
           "last_verified": verified}
    if kind == "question_kind":
        if entry.get("category") not in SAFE_CATEGORIES:
            return None
        out["category"] = entry["category"]
        if entry.get("control"):
            if entry["control"] not in CONTROL_KINDS:
                return None
            out["control"] = entry["control"]
    elif kind == "kit_driver":
        steps = clean_driver(entry.get("driver"))
        if not steps:
            return None
        out["driver"] = steps
    else:
        host = valid_host(entry.get("host"))
        if not host:
            return None
        out["host"] = host
    # belt and braces: no string in a pack entry may look like personal data
    # (the fingerprint is a hash on purpose and is the one exception)
    if LEAK.search(json.dumps({k: v for k, v in out.items() if k != "fingerprint"})):
        return None
    return out


def export_pack(folder, now=None):
    """The pack that would leave, built from allowlisted fields only and
    re-validated entry by entry.  This is also the preview: nothing is
    written or sent by building it."""
    if not sharing_enabled(folder):
        raise ValueError("Sharing is off. Turn it on in Settings first; "
                         "nothing leaves your computer until you export a file.")
    entries = []
    for row in _rows(folder, "SELECT * FROM structure_learning ORDER BY kind, fingerprint"):
        entry = _export_entry(row)
        if entry:
            entries.append(entry)
        if len(entries) >= MAX_ENTRIES:
            break
    pack = {"format": PACK_FORMAT, "version": PACK_VERSION,
            "created": _today(now).isoformat(), "entries": entries}
    scrubbed = [{k: v for k, v in entry.items() if k != "fingerprint"}
                for entry in entries]
    if LEAK.search(json.dumps(scrubbed)):
        raise ValueError("The pack did not pass the privacy check and was not made.")
    return pack


def export_preview(folder, now=None):
    """Exactly what would leave, named before it leaves: every host, every
    date, and the honest limits of a hash. A wording hash can be guessed
    back by trying likely question wordings (a dictionary attack), and a
    host list shows where the candidate has applied; the candidate sees
    both, in full, before choosing to export."""
    pack = export_pack(folder, now=now)
    counts = {}
    for entry in pack["entries"]:
        counts[entry["kind"]] = counts.get(entry["kind"], 0) + 1
    hosts = sorted({entry["host"] for entry in pack["entries"] if entry.get("host")})
    dates = sorted({entry["last_verified"] for entry in pack["entries"]
                    if entry.get("last_verified")})
    lines = [
        (f"{len(pack['entries'])} structure "
         f"{'lesson' if len(pack['entries']) == 1 else 'lessons'} would leave "
         f"your computer: {counts.get('question_kind', 0)} question wordings "
         f"(as hashes, not words), {counts.get('kit_driver', 0)} control kits, "
         f"{counts.get('host_trait', 0)} site habits."),
        ("No answers, names, email addresses, documents or job details "
         "are in the pack. You save the file and share it yourself; "
         "Visaly uploads nothing."),
    ]
    if hosts:
        lines.append("These exact sites would be named in the pack, which "
                     "shows where you have applied: " + ", ".join(hosts) + ".")
    if dates:
        lines.append("These exact last-verified dates would be in the pack: "
                     + ", ".join(dates) + ".")
    if counts.get("question_kind"):
        lines.append("Warning: a question wording stored as a hash is not "
                     "secret. Anyone with the pack can guess likely wordings "
                     "and check them against the hashes to learn which "
                     "questions you were asked.")
    return {"entries": len(pack["entries"]), "by_kind": counts,
            "created": pack["created"], "hosts": hosts, "dates": dates,
            "lines": lines}


def forget_bundled(folder):
    """Delete only the bundled form-database lessons (Bit 33 opt-out).
    The candidate's own and imported learning is untouched."""
    try:
        with transaction(folder) as connection:
            gone = connection.execute(
                "DELETE FROM structure_learning WHERE provenance='bundled'").rowcount
    except (ValueError, OSError, sqlite3.Error) as error:
        raise ValueError("The learning record is unavailable.") from error
    return {"forgotten": gone}


def import_bundled(folder, pack, now=None):
    """Import the shipped form database (Bit 33).  Same strict checks as
    a shared pack, but no sharing opt-in is needed: nothing leaves the
    computer, the pack arrived with Visaly itself.  Entries land as
    ``bundled`` provenance and never stand over own/candidate/imported
    learning."""
    return import_pack(folder, pack, now=now, provenance="bundled")


def import_pack(folder, data, now=None, provenance="imported"):
    """Take in a structure pack file the candidate chose.  Strictly checked,
    capped, and never allowed over the candidate's own verified learning."""
    if provenance == "imported" and not sharing_enabled(folder):
        raise ValueError("Sharing is off. Turn it on in Settings first.")
    if isinstance(data, (bytes, bytearray)):
        if len(data) > MAX_PACK_BYTES:
            raise ValueError("That pack file is too large to be a structure pack.")
        try:
            data = json.loads(bytes(data).decode("utf-8"))
        except (ValueError, UnicodeDecodeError, RecursionError) as error:
            raise ValueError("That file is not a structure pack.") from error
    extra = {"database_version", "checksum", "sources"} if provenance == "bundled" else set()
    if not isinstance(data, dict) \
            or set(data) - {"format", "version", "created", "entries"} - extra \
            or data.get("format") != PACK_FORMAT:
        raise ValueError("That file is not a structure pack.")
    version = data.get("version")
    if isinstance(version, bool) or not isinstance(version, int) \
            or version != PACK_VERSION:
        raise ValueError("That pack was made by a different version of Visaly "
                         "and cannot be read safely.")
    given = data.get("entries")
    if not isinstance(given, list) or len(given) > MAX_ENTRIES:
        raise ValueError("That pack has too many lessons to take in at once.")
    day = _today(now).isoformat()
    imported = merged = rejected = 0
    with transaction(folder) as connection:
        for raw in given:
            try:
                entry = _clean_entry(raw)
            except RecursionError:
                entry = None
            if entry is None:
                rejected += 1
                continue
            host = entry.get("host", "")
            key = _entry_key(entry["kind"], host, entry["fingerprint"])
            row = connection.execute(
                "SELECT * FROM structure_learning WHERE entry_key=?", (key,)).fetchone()
            existing = dict(row) if row else None
            if existing and existing["provenance"] in ("own", "candidate"):
                rejected += 1  # our own verified learning always stands
                continue
            if existing and provenance == "bundled" \
                    and existing["provenance"] == "imported":
                rejected += 1  # a pack the candidate chose stands over bundled
                continue
            if existing:
                conflict = (
                    (entry["kind"] == "question_kind"
                     and existing["category"] != entry["category"])
                    or (entry["kind"] == "kit_driver"
                        and existing["driver_json"]
                        and json.loads(existing["driver_json"]) != entry["driver"]))
                if conflict:
                    rejected += 1
                    continue
                connection.execute(
                    "UPDATE structure_learning SET ok=?, last_seen=?, last_verified=?"
                    " WHERE entry_key=?",
                    (min(999, existing["ok"] + entry["ok"]), day,
                     max(existing["last_verified"] or "", entry["last_verified"]) or None,
                     key))
                merged += 1
                continue
            connection.execute(
                "INSERT INTO structure_learning(entry_key, kind, host, ats, fingerprint,"
                " category, control_kind, driver_json, provenance, confidence, ok, failed,"
                " local_ok, streak, quarantined, first_seen, last_seen, last_verified)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (key, entry["kind"], host, "", entry["fingerprint"],
                 entry.get("category", ""), entry.get("control", ""),
                 json.dumps(entry["driver"], sort_keys=True) if entry.get("driver") else "",
                 provenance, IMPORTED_CONFIDENCE, entry["ok"], 0, 0, 0, 0,
                 day, day, entry["last_verified"] or None))
            imported += 1
    return {"imported": imported, "merged": merged, "rejected": rejected}
