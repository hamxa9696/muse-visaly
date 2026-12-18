"""A Documents folder the candidate can read: their own documents sorted by kind, and every
application's CV, cover letter and answers under the company and job, grouped by where the
application stands. Visaly's working files keep their internal names (the code relies on them);
this folder is a readable view of them, rebuilt whenever something changes.

    Documents/
      Your documents/  CVs, Cover letters, Certificates, LinkedIn profile, Other
      Applications/    Ready to send, Sent - waiting for a reply, Interviews and tests,
                       Offers, Not selected, Being prepared
        Company - Job (Country)/  <Name> - CV - Company - Job.pdf, ... , Answers given.txt

Files are hard links (no extra space; a copy where links are not possible). Only what Visaly
put there is ever removed: a file the candidate adds themselves is left alone.
"""

import json
import os
import shutil
import threading
import time
from pathlib import Path

from . import naming, tracking
from .db import transaction

ROOT = "Documents"
MANIFEST = ".visaly-made.json"
YOURS = {"cv": "CVs", "letter": "Cover letters", "certificate": "Certificates",
         "linkedin": "LinkedIn profile", "other": "Other"}
STAGES = {
    "docs_ready": "Ready to send",
    "submitted": "Sent - waiting for a reply", "acknowledged": "Sent - waiting for a reply",
    "assessment": "Interviews and tests", "interview": "Interviews and tests",
    "offer": "Offers", "rejected": "Not selected",
}
PREPARING = "Being prepared"
README = """This folder is kept up to date by Visaly.

Your documents   the CVs, letters and certificates you gave Visaly, sorted by kind.
Applications     each job Visaly prepared, under where it stands now. In each job's folder:
                 the CV and cover letter sent (PDF and Word) and the answers given on the form.

To add documents, use Documents in Visaly (or drop them on its page): files put here by hand
are kept, but Visaly does not read them.
"""
_lock = threading.Lock()


def _safe_parent(root, target):
    """Create target's folders under root, refusing any planted symlink on
    the way: a link inside Documents must never become a write path to the
    rest of the candidate's computer."""
    relative = target.parent.relative_to(root)
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("A folder in Documents is a link; refusing to write through it.")
        current.mkdir(mode=0o700, exist_ok=True)
    return target


def _place(root, source, target, made):
    if source.is_symlink() or not source.is_file():
        return
    _safe_parent(root, target)
    if target.is_symlink() or target.exists():
        target.unlink()  # the link itself, never what it points at
    try:
        os.link(source, target)
    except OSError:
        shutil.copyfile(source, target)
    made.append(str(target))


def _write(root, target, text, made):
    _safe_parent(root, target)
    if target.is_symlink():
        target.unlink()
    target.write_text(text, "utf-8")
    target.chmod(0o600)
    made.append(str(target))


def _kind_of(folder, name, text):
    """Content-first kind (Bit 62), candidate override respected — the
    same sorting as the Documents page, so a letter inside a CV folder
    lands under Cover letters here too."""
    from . import docclass  # noqa: PLC0415
    from .web.vault import FOLDERS, KINDS_FILE  # noqa: PLC0415

    def read(filename):
        try:
            data = json.loads((folder / "onboarding" / filename).read_text("utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError, AttributeError):
            return {}

    override = read(KINDS_FILE).get(name)
    if override in docclass.KINDS:
        return override
    given = read(FOLDERS).get(name)
    return docclass.classify(name, text, given if isinstance(given, str) else "")["kind"]


def _answers_text(path):
    try:
        data = json.loads(path.read_text("utf-8"))
        answers = data.get("answers") if isinstance(data, dict) else {}
        answers = answers if isinstance(answers, dict) else {}
    except (OSError, ValueError, AttributeError):
        return ""
    lines = [f"{' '.join(str(q).split()).strip(' *')}\n  {' '.join(str(a).split())}"
             for q, a in answers.items() if str(a).strip()]
    return "Answers given on the application form\n\n" + "\n\n".join(lines) + "\n" if lines else ""


def build(folder):
    """Bring the Documents folder up to date. Returns its path."""
    folder = Path(folder)
    root = folder / ROOT
    if root.is_symlink():
        raise ValueError("Documents is a link, not a local folder.")
    with _lock:
        root.mkdir(mode=0o700, exist_ok=True)
        manifest = root / MANIFEST
        try:
            before = json.loads(manifest.read_text("utf-8")) \
                if not manifest.is_symlink() else []
        except (OSError, ValueError):
            before = []
        if not isinstance(before, list):
            before = []
        before = [entry for entry in before if isinstance(entry, str)]
        made = []
        # the candidate's own documents, by kind
        sources = folder / "onboarding" / "sources"
        for original in sorted(sources.glob("*")) \
                if sources.is_dir() and not sources.is_symlink() else []:
            if original.is_symlink() or not original.is_file() \
                    or original.name.startswith("."):
                continue
            text_file = sources.parent / f"{original.name}.txt"
            text = text_file.read_text("utf-8", errors="replace")[:4000] \
                if text_file.is_file() and not text_file.is_symlink() else ""
            kind = _kind_of(folder, original.name, text)
            if kind == "notes":
                continue
            _place(root, original,
                   root / "Your documents" / YOURS.get(kind, "Other") / original.name, made)
        # every application, under where it stands
        try:
            with transaction(folder) as connection:
                report = tracking.report(connection)
                countries = {}
                for row in connection.execute(
                        "SELECT a.id, j.job_json FROM applications a "
                        "JOIN jobs j ON j.id = a.job_id"):
                    try:
                        job = json.loads(row["job_json"])
                    except ValueError:
                        job = {}
                    countries[row["id"]] = job.get("country") or "" \
                        if isinstance(job, dict) else ""
        except (ValueError, OSError):
            report, countries = {"applications": []}, {}
        for item in report.get("applications", []) if isinstance(report, dict) else []:
            if not isinstance(item, dict) or not item.get("application_id"):
                continue
            app = folder / "applications" / str(item["application_id"])
            if app.is_symlink():
                continue
            papers = [p for p in ("cv.pdf", "letter.pdf", "cv.docx", "letter.docx")
                      if (app / p).is_file() and not (app / p).is_symlink()]
            if not papers:
                continue
            stage = STAGES.get(item["status"], PREPARING)
            code = countries.get(item["application_id"]) or ""
            from .web.places import COUNTRY_NAMES  # noqa: PLC0415
            country = COUNTRY_NAMES.get(code, code)
            name = naming.clean(f"{item['company']} - {item['title']}" + (f" ({country})" if country else ""), 120)
            home = root / "Applications" / stage / name
            for paper in papers:
                readable = naming.display_name(app / paper) or paper
                _place(root, app / paper, home / readable, made)
            answers = _answers_text(app / "answers.json")
            if answers:
                _write(root, home / "Answers given.txt", answers, made)
        _write(root, root / "About this folder.txt", README, made)
        # take away only what Visaly put here before and no longer belongs:
        # resolved containment, so a manifest entry (or a planted link)
        # can never name a file outside Documents for deletion
        keep = set(made)
        root_resolved = root.resolve()
        for old in before:
            path = Path(old)
            if old in keep or root not in path.parents:
                continue
            if path.is_symlink():
                path.unlink()  # the link itself is Visaly's to remove
            elif path.is_file() and root_resolved in path.resolve().parents:
                path.unlink()
        for directory in sorted(
                (p for p in root.rglob("*") if p.is_dir() and not p.is_symlink()),
                key=lambda p: -len(p.parts)):
            try:
                directory.rmdir()  # only when empty
            except OSError:
                pass
        if manifest.is_symlink():
            manifest.unlink()
        manifest.write_text(json.dumps(made, ensure_ascii=False), "utf-8")
        manifest.chmod(0o600)
    return root


_last = {"at": 0.0}


def refresh(folder, every=20):
    """build(), at most every `every` seconds; never raises (the folder is only a view)."""
    if time.time() - _last["at"] < every:
        return None
    _last["at"] = time.time()
    try:
        return build(folder)
    except Exception:  # noqa: BLE001
        return None


def _inside(root, relative):
    """The path under the Documents folder, or ValueError for anything outside it."""
    parts = [p for p in str(relative or "").replace("\\", "/").split("/") if p not in ("", ".")]
    if any(p == ".." or p.startswith(".") for p in parts):
        raise ValueError("No such folder.")
    path = root.joinpath(*parts) if parts else root
    # Resolve symlinks too (Bit 27): a link planted in Documents must not
    # become a read path to the rest of the candidate's computer.
    root_resolved, path_resolved = root.resolve(), path.resolve()
    if root_resolved != path_resolved and root_resolved not in path_resolved.parents:
        raise ValueError("No such folder.")
    return path, "/".join(parts)


def listing(folder, relative=""):
    """One folder of the Documents folder, for the app's folder view."""
    root = Path(folder) / ROOT
    if not root.is_dir():
        build(folder)
    path, relative = _inside(root, relative)
    if not path.is_dir():
        raise ValueError("No such folder.")
    folders, files = [], []
    for child in sorted(path.iterdir(), key=lambda p: p.name.casefold()):
        if child.name.startswith(".") or child.is_symlink():
            continue  # a planted link is not listed, counted or followed
        if child.is_dir():
            inside = [p for p in child.rglob("*")
                      if p.is_file() and not p.is_symlink()
                      and not p.name.startswith(".")
                      and not any(part.startswith(".")
                                  for part in p.relative_to(child).parts)]
            folders.append({"name": child.name, "files": len(inside),
                            "changed": max((p.stat().st_mtime for p in inside), default=child.stat().st_mtime)})
        elif child.is_file():
            info = child.stat()
            files.append({"name": child.name, "size": info.st_size, "changed": info.st_mtime,
                          "type": child.suffix.lower().lstrip(".")})
    if relative.startswith("Applications/") and relative.count("/") == 1:
        folders.sort(key=lambda f: -f["changed"])  # newest applications first
    return {"path": relative, "parts": relative.split("/") if relative else [],
            "folders": folders, "files": files}


def file_path(folder, relative):
    """A file in the Documents folder, to show or download from the app."""
    path, _ = _inside(Path(folder) / ROOT, relative)
    if path.is_symlink() or not path.is_file() or path.name == MANIFEST:
        raise ValueError("No such file.")
    return path

