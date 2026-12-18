"""The bundled form database: structure lessons shipped to every user (Bit 33).

One file, ``form_database.json``, travels with Visaly on Mac and Windows
alike (package data, covered by the release checksum manifest).  It is a
structure pack in the Bit 9 format -- question wordings as hashes mapped
to safe kinds, canonical control-kit drivers -- generated reproducibly
from the taxonomy, the question catalogue and the form zoo by
``scripts/build_form_database.py``.  No answers, no candidate data, no
host traits invented without evidence.

On first run, and again when a release carries a newer database version,
the pack is imported into the candidate's own learning record as
``bundled`` provenance: lower confidence than their own verified learning,
which always wins, subject to the same decay and quarantine as imported
knowledge, never re-exported.  The candidate can opt out (which deletes
the bundled lessons) or forget them; opting back in re-imports.
"""

import hashlib
import json
import threading
from datetime import UTC, datetime
from pathlib import Path

from . import policy, structure

DATABASE_VERSION = 1
PACK_FILE = Path(__file__).with_name("form_database.json")
_EXTRA_KEYS = {"database_version", "checksum", "sources"}
_LOCK = threading.RLock()  # ensure vs opt-out: one at a time


def _checksum(entries):
    canonical = json.dumps(entries, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def load_bundled(path=None):
    """The shipped pack, validated: format, version, checksum, and every
    entry through the same strict shape check as a shared pack.  A pack
    that fails any check raises plainly and imports nothing."""
    raw = (path or PACK_FILE).read_bytes()
    if len(raw) > structure.MAX_PACK_BYTES:
        raise ValueError("The bundled form database is too large and was not used.")
    try:
        pack = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as error:
        raise ValueError("The bundled form database is unreadable and was not used.") from error
    if not isinstance(pack, dict) \
            or set(pack) - {"format", "version", "created", "entries"} - _EXTRA_KEYS \
            or pack.get("format") != structure.PACK_FORMAT \
            or pack.get("version") != structure.PACK_VERSION:
        raise ValueError("The bundled form database is not a structure pack and was not used.")
    version = pack.get("database_version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise ValueError("The bundled form database has no version and was not used.")
    entries = pack.get("entries")
    if not isinstance(entries, list) or not entries \
            or len(entries) > structure.MAX_ENTRIES:
        raise ValueError("The bundled form database has no usable lessons and was not used.")
    if pack.get("checksum") != _checksum(entries):
        raise ValueError("The bundled form database failed its checksum and was not used.")
    cleaned = []
    for entry in entries:
        clean = structure._clean_entry(entry)
        if clean is None:
            raise ValueError(
                "The bundled form database contains a lesson that fails the "
                "privacy/shape check and was not used.")
        cleaned.append(clean)
    if structure.LEAK.search(json.dumps(
            [{k: v for k, v in e.items() if k != "fingerprint"} for e in cleaned])):
        raise ValueError("The bundled form database failed the privacy check and was not used.")
    return {**pack, "entries": cleaned}


def _state(folder):
    try:
        return dict(policy.load(folder).get("form_database") or {})
    except (ValueError, OSError):
        return {}


def _save_state(folder, **changes):
    data = policy.load(folder)
    state = dict(data.get("form_database") or {})
    state.update(changes)
    data["form_database"] = state
    policy.save(folder, data)
    return state


def status(folder):
    state = _state(folder)
    try:
        pack = load_bundled()
        shipped, entries = pack["database_version"], len(pack["entries"])
    except (ValueError, OSError):
        shipped, entries = None, 0
    return {
        "shipped_version": shipped,
        "shipped_entries": entries,
        "installed_version": state.get("version"),
        "opted_out": bool(state.get("opted_out")),
        "lines": [
            "Visaly ships with a form database: structure lessons (question "
            "wordings as hashes, control-kit shapes) so every user starts "
            "knowing how common forms work. No answers or personal details "
            "are in it, and your own verified learning always stands over it.",
            ("You have opted out: the bundled lessons were deleted and will "
             "not come back unless you opt in." if state.get("opted_out") else
             f"Database version {state.get('version') or 'not yet imported'} "
             f"is installed; this copy of Visaly ships version {shipped}."),
        ],
    }


def ensure_current(folder):
    """Import the bundled database on first run / when a release ships a
    newer version.  Idempotent, opt-out respected, own learning wins.
    Returns a plain report; never raises into start-up paths."""
    if not folder:
        return {"skipped": "no candidate folder"}
    with _LOCK:
        state = _state(folder)
        if state.get("opted_out"):
            return {"skipped": "opted out", "version": state.get("version")}
        try:
            pack = load_bundled()
        except (ValueError, OSError) as error:
            return {"skipped": str(error)}
        if int(state.get("version") or 0) >= pack["database_version"]:
            return {"skipped": "already current", "version": state.get("version")}
        result = structure.import_bundled(folder, pack)
        if _state(folder).get("opted_out"):
            # Opted out (another process) while importing: the
            # opt-out wins — delete what was just imported and do
            # not stamp a version over their choice.
            structure.forget_bundled(folder)
            return {"skipped": "opted out", "version": state.get("version")}
        _save_state(folder, version=pack["database_version"],
                    imported_at=datetime.now(UTC).isoformat(timespec="seconds"))
        return {**result, "version": pack["database_version"]}


def set_opt_out(folder, out):
    """Opt out deletes the bundled lessons and stops future imports;
    opting back in re-imports the shipped version."""
    with _LOCK:
        if out:
            # Record the choice first, then delete: an ensure racing
            # us re-checks after importing and removes its import.
            _save_state(folder, opted_out=True)
            gone = structure.forget_bundled(folder)
            return {"opted_out": True, **gone}
        _save_state(folder, opted_out=False, version=0)
        return {"opted_out": False, **ensure_current(folder)}


# ------------------------------------------------------------- seed generation

def _canonical_kits():
    """Canonical control-kit snapshots (structure only) for the common
    kits the zoo proves, fingerprinted exactly as the helper fingerprints
    a live snapshot (formlearn.kit_of).  Steps use the ANSWER placeholder."""
    from . import formlearn

    def node(tag, role="", type_="", cls=None, parent=-1):
        return {"tag": tag, "role": role, "type": type_, "cls": cls or [],
                "parent": parent, "text": "", "aria": {}, "target": False}

    kits = {
        # native <select>: open, choose the answer
        "native_select": ([node("select", "combobox")],
                          [{"do": "click", "index": 0},
                           {"do": "select_option", "index": 0, "option": "ANSWER"}]),
        # combobox + listbox options
        "combobox_listbox": ([node("input", "combobox", "text"),
                              node("ul", "listbox"), node("li", "option", parent=1)],
                             [{"do": "click", "index": 0},
                              {"do": "type", "index": 0, "text": "ANSWER"},
                              {"do": "click", "index": 2}]),
        # radio group
        "radio_group": ([node("div", "radiogroup"),
                         node("input", "radio", "radio", parent=0),
                         node("input", "radio", "radio", parent=0)],
                        [{"do": "toggle", "index": 1}]),
        # single checkbox / switch
        "checkbox": ([node("input", "checkbox", "checkbox")],
                     [{"do": "toggle", "index": 0}]),
        "switch": ([node("button", "switch")], [{"do": "toggle", "index": 0}]),
        # plain text box
        "text_box": ([node("input", "textbox", "text")],
                     [{"do": "click", "index": 0},
                      {"do": "type", "index": 0, "text": "ANSWER"}]),
    }
    return {formlearn.kit_of(nodes): steps for nodes, steps in kits.values()}


def build_seed(root):
    """Generate the bundled pack from the taxonomy, catalogue and zoo.

    Deterministic: same sources, same file (sorted entries, fixed created
    date per database version).  Only safe categories, never a sensitive
    wording, conflicts dropped rather than guessed.
    """
    from . import questions, understand

    root = Path(root)
    lessons = {}   # fingerprint -> entry
    conflicts = set()
    sources = {"prototypes": 0, "catalogue": 0, "zoo": 0, "kits": 0}

    def add(label, category, source, control=""):
        if category not in structure.SAFE_CATEGORIES:
            return
        if not label or structure.NEVER_LABEL.search(str(label)):
            return
        fingerprint = structure.wording_fingerprint(label)
        if fingerprint in conflicts:
            return
        existing = lessons.get(fingerprint)
        if existing and existing["category"] != category:
            conflicts.add(fingerprint)
            del lessons[fingerprint]
            return
        if existing:
            return
        entry = {"kind": "question_kind", "fingerprint": fingerprint,
                 "category": category, "ok": 2, "last_verified": "2026-12-17"}
        if control in structure.CONTROL_KINDS:
            entry["control"] = control
        if structure._clean_entry(entry) is None:
            return
        lessons[fingerprint] = entry
        sources[source] += 1

    for category, wordings in sorted(understand.PROTOTYPES.items()):
        for wording in wordings:
            add(wording, category, "prototypes")
    for item in questions.catalogue():
        for example in item.get("examples") or []:
            add(example, item["id"], "catalogue")
    manifest = json.loads((root / "tests/zoo/manifest.json").read_text("utf-8"))
    for fixture in manifest.get("fixtures") or []:
        for label in fixture.get("controls") or []:
            category, _score = understand.classify(label)
            if category:
                add(label, category, "zoo")
    entries = sorted(lessons.values(),
                     key=lambda e: (e["kind"], e["fingerprint"]))
    for fingerprint, steps in sorted(_canonical_kits().items()):
        entry = {"kind": "kit_driver", "fingerprint": fingerprint,
                 "driver": steps, "ok": 2, "last_verified": "2026-12-17"}
        if structure._clean_entry(entry) is not None:
            entries.append(entry)
            sources["kits"] += 1
    entries.sort(key=lambda e: (e["kind"], e["fingerprint"]))
    return {
        "format": structure.PACK_FORMAT,
        "version": structure.PACK_VERSION,
        "database_version": DATABASE_VERSION,
        "created": "2026-12-17",
        "sources": sources,
        "entries": entries,
        "checksum": _checksum(entries),
    }
