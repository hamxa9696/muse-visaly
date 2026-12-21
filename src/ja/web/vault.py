"""The candidate's documents and what Visaly knows from them.

Documents (CVs, letters, certificates, LinkedIn export, notes) live in onboarding/sources with
their extracted text beside them (0 tokens). The knowledge base (writer/kb.yaml) organises them
into facts, stories, strengths, motivations and open questions, each tied to its source; it is
rebuilt on request with one strong-model call and used by the writer only once confirmed.

Run as `python -m ja.web.vault --rebuild` by the dashboard's task worker.
"""

import base64
import json
import shutil
import sys
import uuid
import time
from pathlib import Path

import yaml

from .. import docclass, onboard
from . import state

NOTES = "candidate-interview-notes.txt"  # the candidate's own answers: read first by the build
KINDS = (
    ("linkedin", r"linkedin"),
    ("cv", r"resum|\bcvs?\b|_cv|cv_|curriculum"),
    ("letter", r"letter|\bcl\b"),
    ("certificate", r"certif|coursera|alison|udemy|edx|diploma|degree|transcript|award|licen[cs]e"),
)
LABELS = docclass.LABELS
KINDS_FILE = "kinds.json"  # document name -> the kind the candidate chose (override)
PRIMARY_FILE = "primary-cv.json"  # {"name": ...} the CV Visaly leads with


def _sources():
    return onboard.workspace(state.folder())


def _kb_path():
    return state.folder() / "writer" / "kb.yaml"


FOLDERS = "folders.json"  # document name -> the folder it was given from ("Certificates/2024")


def _folders():
    try:
        data = json.loads((_sources().parent / FOLDERS).read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(k): v for k, v in data.items() if isinstance(v, str)} \
        if isinstance(data, dict) else {}


def _overrides():
    try:
        data = json.loads((_sources().parent / KINDS_FILE).read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(k): v for k, v in data.items() if v in docclass.KINDS} \
        if isinstance(data, dict) else {}


def _primary_choice():
    try:
        data = json.loads((_sources().parent / PRIMARY_FILE).read_text("utf-8"))
    except (OSError, ValueError):
        return ""
    return str(data.get("name") or "") if isinstance(data, dict) else ""


def classify(name, text):
    """Content-first kind (Bit 62): what the document says outranks its
    name and the slot/folder it was given in. A candidate override wins."""
    override = _overrides().get(name)
    result = docclass.classify(name, text, _folders().get(name) or "")
    if override:
        return {**result, "kind": override, "confidence": 1.0,
                "reasons": ["you chose this"], "override": True}
    return {**result, "override": False}


def kind_of(name, text):
    return classify(name, text)["kind"]


def _kind(name, text):
    return docclass.classify(name, text)["kind"]


def set_kind(name, kind=None, primary=False):
    """The candidate corrects the sorting, or picks the main CV.
    Stored beside the documents; content sorting never overwrites it."""
    name = _clean_name(name)
    if not (_sources() / name).is_file() and not (_sources().parent / f"{name}.txt").is_file():
        raise ValueError("No such document.")
    if kind is not None:
        if kind not in docclass.KINDS:
            raise ValueError("Choose CV, cover letter, certificate or other.")
        known = _overrides()
        known[name] = kind
        path = _sources().parent / KINDS_FILE
        path.write_text(json.dumps(known, ensure_ascii=False, indent=1), "utf-8")
        path.chmod(0o600)
    if primary:
        path = _sources().parent / PRIMARY_FILE
        path.write_text(json.dumps({"name": name}), "utf-8")
        path.chmod(0o600)
    return documents()


def _kb():
    """kb.yaml as a dict with list-of-dict sections, whatever is on disk:
    a corrupt or hand-mangled file reads as empty sections, never a crash."""
    path = _kb_path()
    if not path.is_file() or path.is_symlink():
        return {}
    try:
        from ..writer import kb as kbmod  # noqa: PLC0415

        kb = kbmod.load_capped(path)  # 5 MB + anchor-expansion cap
    except (OSError, ValueError, yaml.YAMLError):
        return {}
    if not isinstance(kb, dict):
        return {}
    for key in ("facts", "stories", "values", "motivation", "inferences"):
        items = kb.get(key)
        kb[key] = [i for i in items if isinstance(i, dict)] \
            if isinstance(items, list) else []
        for item in kb[key]:
            for field in ("skills", "families", "when", "evidence"):
                if field in item and not isinstance(item[field], list):
                    item[field] = []
    if not isinstance(kb.get("gaps"), list):
        kb["gaps"] = []
    if not isinstance(kb.get("answers"), dict):
        kb["answers"] = {}
    return kb


def documents():
    sources = _sources()
    built = _kb_path().stat().st_mtime if _kb_path().is_file() else 0
    kb = _kb()
    cited = {str(f.get("source")) for f in kb.get("facts", []) if f.get("source")}
    cited |= {str(m.get("source")) for m in kb.get("motivation", []) if m.get("source")}
    rows = []
    for text_file in sorted(sources.parent.glob("*.txt")):
        name = text_file.name[: -len(".txt")]
        original = sources / name
        text = text_file.read_text("utf-8", errors="replace")
        added = (original if original.is_file() else text_file).stat().st_mtime
        found = classify(name, text)
        kind = found["kind"]
        import hashlib as _hashlib  # noqa: PLC0415
        rows.append({
            "name": name, "kind": kind, "label": LABELS[kind], "characters": len(text.strip()),
            "added": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(added)),
            "readable": len(text.strip()) >= 80, "has_file": original.is_file(),
            "new": added > built, "cited": name in cited,
            "preview": " ".join(text.split())[:240], "folder": _folders().get(name),
            "confidence": found["confidence"], "reasons": found["reasons"],
            "override": found["override"],
            "digest": _hashlib.sha256(" ".join(text.split()).casefold().encode()).hexdigest()[:16]
            if text.strip() else "",
            "version": docclass.cv_version_score(name, text, added) if kind == "cv" else None,
        })
    # duplicates: identical readable text under different names
    seen = {}
    for row in sorted(rows, key=lambda r: (
            -(r["version"] or {}).get("score", 0) if r["version"] else 0,
            r["name"].casefold())):
        row["duplicate_of"] = seen.get(row["digest"]) if row["digest"] else None
        if row["digest"] and row["digest"] not in seen:
            seen[row["digest"]] = row["name"]
    # several CVs: recommend the most current readable one; ask when close
    cvs = [r for r in rows if r["kind"] == "cv" and r["readable"]
           and not r["duplicate_of"]]
    cvs.sort(key=lambda r: -(r["version"] or {}).get("score", 0))
    chosen = _primary_choice()
    primary = chosen if any(r["name"] == chosen and r["kind"] == "cv"
                            for r in rows) else \
        (cvs[0]["name"] if cvs else "")
    close = len(cvs) > 1 and not chosen and \
        (cvs[0]["version"]["score"] - cvs[1]["version"]["score"]) < 6
    for row in rows:
        row["primary_cv"] = bool(primary) and row["name"] == primary
    rows.sort(key=lambda r: (list(LABELS).index(r["kind"]), r["name"].casefold()))
    counts = {}
    for row in rows:
        counts[row["kind"]] = counts.get(row["kind"], 0) + 1
    return {"documents": rows, "pending": sum(r["new"] for r in rows),
            "supported": sorted(onboard.SUPPORTED), "counts": counts,
            "primary_cv": primary or None,
            "cv_choice_needed": bool(close),
            "cv_candidates": [r["name"] for r in cvs[:4]]}


WINDOWS_RESERVED = {"con", "prn", "aux", "nul",
                    *(f"com{n}" for n in range(1, 10)),
                    *(f"lpt{n}" for n in range(1, 10))}


def _clean_name(name):
    """A document filename safe on Mac and Windows alike, or ValueError in
    plain words: separators from either system, no drive/ADS colon, no
    reserved device names, no trailing dots/spaces Windows would strip."""
    name = str(name or "").replace("\\", "/").rsplit("/", 1)[-1]
    if not name or name != name.strip() or name.startswith(".") or ":" in name \
            or any(ord(c) < 0x20 or c in '<>"|?*' for c in name) \
            or name != name.rstrip(". ") \
            or Path(name).stem.casefold() in WINDOWS_RESERVED \
            or len(name.encode("utf-8")) > 200:
        raise ValueError("Give the file a normal name.")
    return name


def upload(name, data, folder=None):
    name = _clean_name(name)
    folder = "/".join(part for part in str(folder or "").replace("\\", "/").split("/")
                      if part and part not in (".", ".."))[:200]
    if name.endswith(".txt") and name.startswith("candidate-"):
        raise ValueError("Give the file a normal name.")
    if Path(name).suffix.lower() not in onboard.SUPPORTED:
        raise ValueError("Visaly reads PDF, Word (.docx), text and Markdown files. Save images "
                         "of certificates as PDF first.")
    encoded = str(data or "").split(",", 1)[-1]
    if len(encoded) > 28_000_000:  # refuse before decoding a huge body (Bit 27)
        raise ValueError("Files up to 20 MB.")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, TypeError) as error:
        raise ValueError("That file could not be read.") from error
    if len(raw) > 20_000_000:
        raise ValueError("Files up to 20 MB.")
    suffix = Path(name).suffix.lower()
    magic = {".pdf": b"%PDF-", ".docx": b"PK\x03\x04"}
    if suffix in magic and not raw.startswith(magic[suffix]):
        raise ValueError("That file's contents do not match its name.")
    if suffix in (".txt", ".md"):
        try:
            raw.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ValueError("That text file is not readable text.") from error
    target = _sources() / name
    if target.is_file() and not target.is_symlink():
        if target.read_bytes() == raw:  # the same document again (a folder given twice)
            return {"name": name, "same": True, "characters": 0,
                    "truncated": False, "warning": None}
    if target.exists() or target.is_symlink():
        stem, suffix = Path(name).stem, Path(name).suffix
        tag = _clean_name(folder) if folder else ""
        tag = Path(tag).stem if tag else ""
        for n in range(2, 500):  # another document of the same name, from another folder
            name = f"{stem} ({tag})" + suffix if n == 2 and tag else f"{stem} ({n}){suffix}"
            target = _sources() / name
            if not target.exists() and not target.is_symlink():
                break
        else:
            # every numbered name taken: a unique one, never an overwrite
            name = f"{stem} ({uuid.uuid4().hex[:8]}){suffix}"
            target = _sources() / name
    with target.open("xb") as handle:  # exclusive: a race cannot overwrite
        handle.write(raw)
    target.chmod(0o600)
    try:
        extracted, truncated = onboard.extract_text_report(target)
        content = extracted.strip()
    except Exception as error:  # noqa: BLE001 - a damaged file is reported, not fatal
        target.unlink(missing_ok=True)
        raise ValueError(f"Could not read {name}: {str(error)[:120]}") from error
    text_file = target.parent.parent / f"{name}.txt"
    if text_file.is_symlink():
        text_file.unlink()
    text_file.write_text(content, "utf-8")
    text_file.chmod(0o600)
    if folder:
        known = _folders()
        known[name] = folder
        path = _sources().parent / FOLDERS
        path.write_text(json.dumps(known, ensure_ascii=False, indent=1), "utf-8")
        path.chmod(0o600)
    found = classify(name, content)
    warning = None
    if truncated:
        warning = ("That document is very long, so Visaly read only the "
                   f"first {onboard.MAX_TEXT:,} characters and cut the "
                   "rest. Split it into smaller documents if the end "
                   "matters.")
    elif len(content) < 80:
        warning = ("Almost no text could be read: a scanned image? "
                   "Visaly can only use text it can read.")
    return {"name": name, "characters": len(content),
            "kind": found["kind"], "label": LABELS[found["kind"]],
            "confidence": found["confidence"], "reasons": found["reasons"],
            "given_folder": folder or None,
            "truncated": truncated,
            "warning": warning}


def remove(name):
    """Move a document out of use (kept in onboarding/removed, never deleted)."""
    name = _clean_name(name)
    sources = _sources()
    shelf = sources.parent / "removed"
    if shelf.is_symlink():
        raise ValueError("No such document.")
    shelf.mkdir(mode=0o700, exist_ok=True)
    found = False
    for path in (sources / name, sources.parent / f"{name}.txt"):
        if path.is_file() and not path.is_symlink():
            destination = shelf / path.name
            if destination.exists() or destination.is_symlink():
                destination = shelf / f"{path.stem} ({uuid.uuid4().hex[:8]}){path.suffix}"
            shutil.move(str(path), destination)
            found = True
    if not found:
        raise ValueError("No such document.")
    return documents()


def answer_gap(question, answer):
    """The candidate's answer to a question the documents leave open: kept as their own words,
    read first at the next rebuild."""
    question, answer = str(question).strip()[:400], str(answer).strip()[:3000]
    if not question or not answer:
        raise ValueError("Write an answer first.")
    notes = _sources().parent / NOTES
    entry = f"Q: {question}\nA: {answer}\n\n"
    with notes.open("a", encoding="utf-8") as out:
        out.write(entry)
    notes.chmod(0o600)
    answered = _answered()
    answered[question] = answer
    (state.folder() / "writer" / "gap-answers.json").write_text(
        json.dumps(answered, ensure_ascii=False, indent=1), "utf-8")
    return knowledge()


def _answered():
    path = state.folder() / "writer" / "gap-answers.json"
    try:
        data = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


SEEN = "kb-confirmed-items.json"  # the wording of every item the candidate last confirmed


def _item_key(item):
    text = item.get("text") or item.get("description") or item.get("claim") or \
        " ".join(str(item.get(k) or "") for k in ("situation", "action", "result"))
    return " ".join(str(text).casefold().split())[:400]


def _confirmed_seen():
    try:
        data = json.loads((state.folder() / "writer" / SEEN).read_text("utf-8"))
    except (OSError, ValueError):
        return None
    return {str(item) for item in data} if isinstance(data, list) else None


def knowledge():
    kb = _kb()
    if not kb:
        return {"built": False}
    seen = _confirmed_seen()
    stamp = kb.get("confirmed")
    stamp = stamp if isinstance(stamp, dict) else {}
    if seen is None and stamp and all(i.get("confirmed") for key in ("stories", "values", "motivation", "inferences")
                                      for i in kb.get(key, [])):
        # confirmed before this record existed: what is there now is what was confirmed
        seen = {_item_key(i) for key in ("facts", "stories", "values", "motivation", "inferences")
                for i in kb.get(key, [])}
        path = state.folder() / "writer" / SEEN
        path.write_text(json.dumps(sorted(seen), ensure_ascii=False), "utf-8")
        path.chmod(0o600)

    def new(item, flag=True):
        """Not yet confirmed by the candidate: its own flag, or (for facts, which have none)
        wording that was not there when they last confirmed."""
        if seen is not None:
            return _item_key(item) not in seen
        if not stamp:
            return True
        return not flag
    sources = {}
    for fact in kb.get("facts", []):
        sources.setdefault(fact.get("type", "other"), []).append(
            {"id": fact.get("id"), "key": _item_key(fact), "edited": bool(fact.get("edited_from")),
             "own": fact.get("source") == "your own words",
             "text": fact.get("text") or fact.get("description"),
             "source": fact.get("source"), "skills": fact.get("skills", [])[:6],
             "new": new(fact)})
    answered = _answered()
    path = _kb_path()
    fresh = {
        "facts": sum(1 for f in kb.get("facts", []) if new(f)),
        **{key: sum(1 for item in kb.get(key, []) if new(item, bool(item.get("confirmed"))))
           for key in ("stories", "values", "motivation", "inferences")},
    }
    return {
        "built": True,
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(path.stat().st_mtime)),
        "confirmed": bool(stamp) and not sum(fresh.values()), "confirmed_at": stamp.get("at") if stamp else None,
        "unconfirmed": sum(fresh.values()), "new_by_tab": fresh,
        "current_title": kb.get("current_title"),
        "facts": sources,
        "stories": [{"id": s.get("id"), "key": _item_key(s), "situation": s.get("situation"), "action": s.get("action"),
                     "result": s.get("result"), "skills": s.get("skills", [])[:6],
                     "confirmed": bool(s.get("confirmed")), "new": new(s, bool(s.get("confirmed")))} for s in kb.get("stories", [])],
        "values": [{"key": _item_key(v), "text": v.get("text"), "families": v.get("families", []),
                    "confirmed": bool(v.get("confirmed")), "new": new(v, bool(v.get("confirmed")))} for v in kb.get("values", [])],
        "motivation": [{"key": _item_key(m), "text": m.get("text"), "when": m.get("when", [])[:5],
                        "confirmed": bool(m.get("confirmed")), "new": new(m, bool(m.get("confirmed")))} for m in kb.get("motivation", [])],
        "inferences": [{"key": _item_key(i), "claim": i.get("claim"), "shown_as": i.get("shown_as"),
                        "confidence": i.get("confidence"), "confirmed": bool(i.get("confirmed")), "new": new(i, bool(i.get("confirmed")))}
                       for i in kb.get("inferences", [])],
        "gaps": [{"question": g if isinstance(g, str) else g.get("question", str(g)),
                  "answer": answered.get(g if isinstance(g, str) else g.get("question", ""))}
                 for g in kb.get("gaps", [])],
        "answered": len(answered),
    }


def confirm():
    from ..writer import kb as kbmod  # noqa: PLC0415

    kbmod.confirm(_kb_path())
    kb = _kb()
    items = [_item_key(item) for key in ("facts", "stories", "values", "motivation", "inferences")
             for item in kb.get(key, [])]
    path = state.folder() / "writer" / SEEN
    path.write_text(json.dumps(sorted(set(items)), ensure_ascii=False), "utf-8")
    path.chmod(0o600)
    return knowledge()


SECTIONS = {  # what the candidate may change in each part of the knowledge base
    "facts": ("text",), "stories": ("situation", "action", "result"), "values": ("text",),
    "motivation": ("text",), "inferences": ("claim", "shown_as"),
}
EDITS = "kb-edits.json"  # the candidate's own changes, put back after every update


def _edits():
    try:
        data = json.loads((state.folder() / "writer" / EDITS).read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    for section in SECTIONS:
        if not isinstance(data.get(section), dict):
            data.pop(section, None)
    if not isinstance(data.get("added"), list):
        data.pop("added", None)
    else:
        data["added"] = [i for i in data["added"] if isinstance(i, dict)]
    return data


def _write_json(name, value):
    path = state.folder() / "writer" / name
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=1), "utf-8")
    path.chmod(0o600)


def _apply(item, section, change):
    for field in SECTIONS[section]:
        if field in change:
            item[field] = str(change[field]).strip()
    if section == "facts" and "text" in change:
        item["description"] = item["text"]
    item["confirmed"] = True  # the candidate's own words need no further check
    return item


def _remember_seen(items):
    seen = _confirmed_seen() or set()
    _write_json(SEEN, sorted(seen | {_item_key(i) for i in items}))


def _restamp(kb):
    """The candidate's own edit/addition is their confirmation of the base
    as it now stands: refresh the recorded digest so the writer's
    digest check does not reject their own words."""
    stamp = kb.get("confirmed")
    if isinstance(stamp, dict) and stamp.get("digest"):
        from ..writer import kb as kbmod  # noqa: PLC0415

        stamp["digest"] = kbmod.content_digest(kb)


def edit(section, key, change=None, delete=False):
    """Change or remove one item the candidate sees on the Documents page. The change is kept
    and put back after every update of what Visaly knows."""
    from ..writer import kb as kbmod  # noqa: PLC0415

    if section not in SECTIONS:
        raise ValueError("Unknown part of what Visaly knows.")
    kb = _kb()
    items = kb.get(section) or []
    found = next((i for i in items if _item_key(i) == key), None)
    if found is None:
        raise ValueError("That item has changed since the page was loaded: reload and try again.")
    change = {f: v for f, v in (change.items() if isinstance(change, dict) else [])
              if f in SECTIONS[section]}
    if not delete and not any(str(v).strip() for v in change.values()):
        raise ValueError("Write something, or remove the item instead.")
    edits = _edits()
    origin = found.get("edited_from") or key
    if delete:
        items.remove(found)
        edits.setdefault(section, {})[origin] = {"deleted": True}
    else:
        _apply(found, section, change)
        found["edited_from"] = origin
        edits.setdefault(section, {})[origin] = {**edits.get(section, {}).get(origin, {}), **change}
        _remember_seen([found])
    _restamp(kb)
    kbmod.save(_kb_path(), kb)
    _write_json(EDITS, edits)
    return knowledge()


def add_fact(kind, text):
    """A fact in the candidate's own words, for something no document shows."""
    from ..writer import kb as kbmod  # noqa: PLC0415

    text = " ".join(str(text or "").split())
    if len(text) < 8:
        raise ValueError("Write the fact as a full sentence.")
    kb = _kb()
    if not kb:
        raise ValueError("Update what Visaly knows first.")
    item = {"id": f"OWN-{len(_edits().get('added', [])) + 1:03d}", "type": str(kind or "achievement"),
            "text": text, "description": text, "source": "your own words", "skills": [], "confirmed": True}
    kb.setdefault("facts", []).append(item)
    edits = _edits()
    edits.setdefault("added", []).append(item)
    _remember_seen([item])
    _restamp(kb)
    kbmod.save(_kb_path(), kb)
    _write_json(EDITS, edits)
    return knowledge()


def reapply_edits():
    """After an update, the candidate's own changes, removals and added facts are put back."""
    from ..writer import kb as kbmod  # noqa: PLC0415

    kb, edits = _kb(), _edits()
    if not kb or not edits:
        return
    changed = []
    for section in SECTIONS:
        wanted = edits.get(section) or {}
        kept = []
        for item in kb.get(section) or []:
            change = wanted.get(_item_key(item))
            if change and change.get("deleted"):
                continue
            if change:
                item["edited_from"] = _item_key(item)
                changed.append(_apply(item, section, change))
            kept.append(item)
        kb[section] = kept
    have = {i.get("id") for i in kb.get("facts", [])}
    for item in edits.get("added") or []:
        if item.get("id") not in have:
            kb.setdefault("facts", []).append(item)
            changed.append(item)
    if changed:
        _restamp(kb)
    kbmod.save(_kb_path(), kb)
    if changed:
        _remember_seen(changed)


def rebuild():
    from ..writer import build  # noqa: PLC0415

    result = build.build(state.folder().name)
    reapply_edits()
    return {"facts": len(_kb().get("facts", [])), "completeness": result.get("completeness"),
            "tier": result.get("tier")}


if __name__ == "__main__" and "--rebuild" in sys.argv:
    print(json.dumps(rebuild()))
