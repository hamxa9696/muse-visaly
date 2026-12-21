"""One-time onboarding: ingest documents, record answers, compile the profile, check readiness."""

import json
import re
import shutil
import zipfile
from pathlib import Path

from . import docclass, hosts, policy, workflow
from .db import transaction
from .inputs import compile_profile, language_levels, text
from .market import skill_root

SUPPORTED = {".pdf", ".docx", ".txt", ".md"}
PER_SOURCE_CHARS = 12_000
TOTAL_CHARS = 32_000
PER_KIND_CHARS = {"cv": 9_000, "letter": 2_000, "certificate": 1_200,
                  "linkedin": 3_000, "notes": 3_000, "other": 2_000}
ANSWERS_FILE = "onboarding-answers.json"
REQUIRED_ANSWERS = ("name", "email", "city", "languages", "target_countries", "role_families")
SCHEDULE_KEYS = {"daily_at", "slots", "max_per_day", "per_slot"}


def workspace(folder: Path) -> Path:
    path = folder / "onboarding" / "sources"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


BULLET = re.compile(r"^\s*[\u2022\u25aa\u25cf\u25e6\u2023\u2043\u2219\u00b7\u27a2\uf0b7\uf0a7*\u2013-]\s+")
PAGE_NUMBER = re.compile(r"^\s*(page\s*)?\d{1,3}(\s*(of|/)\s*\d{1,3})?\s*$", re.I)


def tidy(text: str) -> str:
    """Plain Markdown-like text a model reads easily: one bullet style ("- "), words split
    across lines joined, page numbers and runs of empty lines dropped."""
    lines = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ").split("\n"):
        line = raw.rstrip()
        if PAGE_NUMBER.match(line):
            continue
        line = BULLET.sub("- ", line)
        if lines and lines[-1].endswith("-") and not lines[-1].endswith(" -") and line[:1].islower():
            lines[-1] = lines[-1][:-1] + line.lstrip()  # "manage-\nment" -> "management"
            continue
        lines.append(line)
    out = "\n".join(lines)
    out = re.sub(r"[ \t]{2,}", " ", out)
    return re.sub(r"\n{3,}", "\n\n", out).strip()


def _docx_text(path: Path) -> str:
    """Headings as #, list items as -, and tables as rows: the layout a model needs to tell a
    job title from a duty, which plain paragraphs lose."""
    from docx import Document

    document = Document(path)
    body = document.element.body
    paragraphs = {id(p._p): p for p in document.paragraphs}
    tables = {id(t._tbl): t for t in document.tables}
    out = []
    for child in body.iterchildren():
        if id(child) in paragraphs:
            p = paragraphs[id(child)]
            text = p.text.strip()
            if not text:
                out.append("")
                continue
            style = (p.style.name if p.style is not None else "") or ""
            level = re.search(r"Heading\s*(\d)", style)
            if style == "Title":
                out.append(f"# {text}")
            elif level:
                out.append("#" * min(int(level.group(1)) + 1, 4) + " " + text)
            elif "List" in style:
                out.append(f"- {text}")
            else:
                out.append(text)
        elif id(child) in tables:
            for row in tables[id(child)].rows:
                cells = []
                for cell in row.cells:
                    value = " ".join(cell.text.split())
                    if value and (not cells or cells[-1] != value):  # merged cells repeat
                        cells.append(value)
                if cells:
                    out.append(" | ".join(cells))
            out.append("")
    return "\n".join(out)


MAX_EXPANDED = 100_000_000  # a .docx is a zip: cap what it may expand to (Bit 27)
MAX_PAGES = 500
MAX_TEXT = 2_000_000


def _check_docx(path: Path) -> None:
    try:
        with zipfile.ZipFile(path) as book:
            infos = book.infolist()
    except zipfile.BadZipFile as error:
        raise ValueError("That Word file could not be read.") from error
    if len(infos) > 2000 or sum(i.file_size for i in infos) > MAX_EXPANDED:
        raise ValueError("That Word file expands too far to read safely.")


def extract_text(path: Path) -> str:
    return extract_text_report(path)[0]


def extract_text_report(path: Path) -> tuple[str, bool]:
    """(text, truncated): text is capped at MAX_TEXT for safety, and
    the caller is told when the cap cut anything (bit82 F2 — the cut
    must never be silent)."""
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        from pypdf import PdfReader

        pages = PdfReader(path).pages
        if len(pages) > MAX_PAGES:
            raise ValueError("That PDF has too many pages to read safely.")
        full = tidy("\n\n".join(page.extract_text() or "" for page in pages))
    elif suffix == ".docx":
        _check_docx(path)
        full = tidy(_docx_text(path))
    else:
        full = tidy(path.read_text("utf-8", errors="replace"))
    return full[:MAX_TEXT], len(full) > MAX_TEXT


def ingest(folder: Path, directory: Path) -> dict:
    """Copy supported documents into the onboarding workspace and extract their text (0 tokens)."""
    directory = Path(directory).expanduser().resolve()
    if not directory.is_dir():
        raise ValueError("Point onboarding at a folder of CVs, letters and certificates.")
    target = workspace(folder)
    added, skipped = [], []
    for path in sorted(directory.iterdir()):
        if path.is_symlink() or not path.is_file() or path.name.startswith("."):
            continue
        if path.suffix.lower() not in SUPPORTED or path.stat().st_size > 20_000_000:
            skipped.append(path.name)
            continue
        shutil.copyfile(path, target / path.name)
        extracted, truncated = extract_text_report(target / path.name)
        content = extracted.strip()
        (target.parent / f"{path.name}.txt").write_text(content, "utf-8")
        added.append({"file": path.name, "characters": len(content),
                      "truncated": truncated})
    if not added:
        raise ValueError("No supported documents found (PDF, DOCX, TXT or MD).")
    return {"added": added, "skipped": skipped, "next": "ja onboard answers FILE"}


def record_answers(folder: Path, path: Path) -> dict:
    """Validate the questionnaire, store profile facts as a citable source, settings in policy."""
    raw = json.loads(Path(path).read_text("utf-8"))
    if not isinstance(raw, dict):
        raise TypeError("Onboarding answers must be a JSON object.")
    missing = [key for key in REQUIRED_ANSWERS if not raw.get(key)]
    if missing:
        raise ValueError(f"Onboarding answers are missing: {', '.join(missing)}.")
    text(raw["name"], "Name", 100)
    text(raw["email"], "Email", 200)
    text(raw["city"], "City", 100)
    language_levels(raw["languages"], "Languages")
    families = set(raw["role_families"]) - {"project_delivery", "business_development_sales"}
    if families:
        raise ValueError(f"Unknown role families: {', '.join(sorted(families))}.")
    schedule = raw.get("schedule", {})
    if set(schedule) - SCHEDULE_KEYS:
        raise ValueError(f"Schedule accepts only: {', '.join(sorted(SCHEDULE_KEYS))}.")
    (workspace(folder) / ANSWERS_FILE).write_text(
        json.dumps(raw, ensure_ascii=False, indent=2) + "\n", "utf-8"
    )
    data = policy.load(folder)
    data.update(
        host=raw.get("host", data.get("host", "auto")),
        schedule={**data.get("schedule", {}), **schedule},
        targets={
            "countries": raw["target_countries"],
            "cities": raw.get("target_cities", []),
            "role_families": raw["role_families"],
            "salary_floor": raw.get("salary_floor"),
        },
        discovery={**data.get("discovery", {}), **raw.get("discovery", {})},
        accept_privacy_notices=bool(raw.get("accept_privacy_notices", False)),
        relocation={
            "needs_sponsorship": bool((raw.get("needs_sponsorship") or {}).get("default", False))
            if isinstance(raw.get("needs_sponsorship"), dict)
            else bool(raw.get("needs_sponsorship", False)),
            "willing_to_relocate": bool(raw.get("willing_to_relocate", True)),
        },
    )
    policy.save(folder, data)
    answers = {
        key: raw[key]
        for key in ("notice_period", "earliest_start", "sensitive_answers", "work_authorisation")
        if key in raw
    }
    if answers:  # merged into the standing answers, never over the others already given
        standing = folder / "answers.json"
        try:
            kept = json.loads(standing.read_text("utf-8")) if standing.is_file() else {}
        except ValueError:
            kept = {}
        standing.write_text(json.dumps({**kept, **answers}, indent=2) + "\n", "utf-8")
    return {"saved": True, "next": "ja onboard compile"}


def source_priority(path):
    """Interview answers, CVs and the LinkedIn profile first, then letters, then the rest."""
    name = path.name.casefold()
    if name.startswith("candidate-interview") or re.search(
        r"linkedin|profile|resume|\bcv\b|_cv|cv_", name
    ):
        rank = 0
    elif re.search(r"letter|\bcl\b|_cl\.", name):
        rank = 1
    else:
        rank = 2
    return rank, name


def _answers_data(folder: Path) -> dict:
    try:
        data = json.loads((workspace(folder) / ANSWERS_FILE).read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


_MANUAL_HINT = "or type one role and one achievement yourself"


def compile_payload(folder: Path) -> dict:
    target = workspace(folder)
    answers_path = target / ANSWERS_FILE
    if not answers_path.is_file():
        raise ValueError(
            "Save your goals and answers first (countries, roles, "
            "languages), then build your profile.")
    sources, budget = {}, TOTAL_CHARS
    # Content-sorted order (Bit 62): the chosen/latest CV first, then
    # other CVs, letters, certificates, the rest — whatever slot or
    # folder each file arrived in.
    try:
        primary = json.loads(
            (target.parent / "primary-cv.json").read_text("utf-8")).get("name")
    except (OSError, ValueError, AttributeError):
        primary = None

    try:
        overrides = json.loads((target.parent / "kinds.json").read_text("utf-8"))
        overrides = overrides if isinstance(overrides, dict) else {}
    except (OSError, ValueError):
        overrides = {}

    def kind_of(name, content):
        return overrides.get(name) or docclass.classify(name, content)["kind"]

    def ranked(extracted):
        name = extracted.name[: -len(".txt")]
        try:
            content = extracted.read_text("utf-8", errors="replace")
        except OSError:
            content = ""
        kind = kind_of(name, content)
        order = {"notes": 0, "cv": 1, "letter": 2, "certificate": 3,
                 "linkedin": 4, "other": 5}.get(kind, 5)
        version = docclass.cv_version_score(name, content)["score"] \
            if kind == "cv" else 0
        return (0 if name == primary else 1, order, -version, name.casefold())

    extracted_files = sorted(target.parent.glob("*.txt"), key=ranked)
    document_map = []
    seen_texts = set()
    for extracted in extracted_files:
        name = extracted.name[: -len(".txt")]
        try:
            whole = extracted.read_text("utf-8")
        except OSError:
            continue
        if len(whole.strip()) < 25 and "interview-notes" not in name \
                and "manual-profile" not in name:
            continue  # junk extraction: never burn a writer call on it
        # A citable source must exist where compile_profile checks
        # (sources/): interview notes and orphan extracts are
        # materialised there, or their evidence can never verify.
        if not (target / name).is_file() and not (target / f"{name}.txt").is_file():
            try:
                (target / f"{name}.txt").write_text(whole, "utf-8")
            except OSError:
                continue
        kind = kind_of(name, whole)
        cap = PER_KIND_CHARS.get(kind, PER_SOURCE_CHARS)
        content = whole[: min(cap, budget)]
        digest = " ".join(whole.split()).casefold()
        if digest and digest in seen_texts:
            continue  # an exact duplicate adds tokens, never facts
        seen_texts.add(digest)
        if content.strip():
            sources[name] = content
            budget -= len(content)
            found = docclass.classify(name, content)
            document_map.append({"name": name, "kind": kind,
                                 "confidence": 1.0 if name in overrides
                                 else found["confidence"],
                                 "primary_cv": name == primary,
                                 "truncated": len(content) < len(whole),
                                 "original_chars": len(whole)})
        if budget <= 0:
            break
    if not sources:
        # No documents at all is a different next step from documents
        # Visaly could not read any words from (Bit 59).
        uploaded = [p for p in target.iterdir()
                    if p.is_file() and p.name != ANSWERS_FILE] \
            if target.is_dir() else []
        if uploaded or extracted_files:
            raise ValueError(
                "Visaly could not read any words from your documents. "
                "Add a CV as a PDF or Word file with selectable text "
                f"(not a photo or scan), then try again — {_MANUAL_HINT}.")
        raise ValueError(
            "Add your documents first — at least your CV, showing a job "
            "title, company and dates plus one thing you achieved there "
            f"— then build your profile, {_MANUAL_HINT}.")
    example = json.loads((skill_root() / "references/profile-example.json").read_text("utf-8"))
    try:
        answers = json.loads(answers_path.read_text("utf-8"))
    except ValueError:
        answers = {}
    if isinstance(answers, dict):  # only what profile building needs,
        keep = ("name", "email", "city", "target_countries", "role_families",
                "languages", "sponsorship", "notice_period", "earliest_start")
        answers = {k: answers[k] for k in keep if k in answers}
    return {"sources": sources, "documents": document_map,
            "answers": answers if isinstance(answers, dict) else {},
            "example": example}


_MONTHS = {name: index for index, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep",
     "oct", "nov", "dec"), 1)}


def _month_value(value):
    """A role date as YYYY-MM from "2021", "2021-06-15" or "Jun 2021"."""
    text = str(value or "").strip()
    if re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", text):
        return text
    if re.fullmatch(r"\d{4}", text):
        return f"{text}-01"
    match = re.fullmatch(r"(\d{4})-(0[1-9]|1[0-2])-\d{2}", text)
    if match:
        return f"{match.group(1)}-{match.group(2)}"
    match = re.fullmatch(r"([A-Za-z]{3,9})\.?\s+(\d{4})", text)
    if match and match.group(1)[:3].casefold() in _MONTHS:
        return f"{match.group(2)}-{_MONTHS[match.group(1)[:3].casefold()]:02d}"
    return text


def repair_draft(result, folder: Path, answers=None):
    """A writer draft with the mechanical gaps filled from the candidate's
    own answers and documents (Bit 59): name/contact/city/languages they
    already gave, a source named by path or with a .txt suffix, "present"
    as an end date, a year-only start, an achievement's missing bullet,
    parent (when there is one role) or skills, and positionings built
    from the role titles when the writer left them out. Nothing factual
    is invented; what is still missing fails validation in plain words."""
    if not isinstance(result, dict):
        return result
    import copy  # noqa: PLC0415

    draft = copy.deepcopy(result)
    answers = answers if isinstance(answers, dict) else _answers_data(folder)
    if not str(draft.get("name") or "").strip() and answers.get("name"):
        draft["name"] = answers["name"]
    contact = draft.get("contact")
    if not isinstance(contact, list) or not [c for c in contact
                                             if isinstance(c, str) and c.strip()]:
        given = [answers.get(key) for key in ("city", "email", "phone", "linkedin")]
        draft["contact"] = [str(c).strip() for c in given
                            if isinstance(c, str) and c.strip()][:5] \
            or ([str(answers["email"])] if answers.get("email") else [])
    if not str(draft.get("city") or "").strip() and answers.get("city"):
        draft["city"] = answers["city"]
    for candidate in (draft.get("languages"), answers.get("languages")):
        if isinstance(candidate, dict) and candidate:
            try:
                draft["languages"] = language_levels(candidate, "Languages")
                break
            except (TypeError, ValueError):
                continue
    else:
        draft.pop("languages", None)
    source_dir = workspace(folder)
    evidence = draft.get("evidence")
    if isinstance(evidence, list):
        roles = [item for item in evidence if isinstance(item, dict)
                 and item.get("type") == "role" and item.get("id")]
        for item in evidence:
            if not isinstance(item, dict):
                continue
            source = str(item.get("source") or "").strip()
            if source:
                name = Path(source.replace("\\", "/")).name
                for candidate in (name, name[:-4] if name.endswith(".txt")
                                  else name + ".txt"):
                    if (source_dir / candidate).is_file():
                        item["source"] = candidate
                        break
                else:
                    item["source"] = name
            if not str(item.get("description") or "").strip():
                item["description"] = str(
                    item.get("bullet") or item.get("title") or "").strip()
            if not str(item.get("source_span") or "").strip():
                item["source_span"] = str(item.get("description")
                                          or "Document")[:160]
            if item.get("type") == "role":
                item["start"] = _month_value(item.get("start"))
                end = item.get("end")
                if isinstance(end, str) and end.strip().casefold() in (
                        "", "present", "current", "now", "ongoing"):
                    item["end"] = None
                elif end is not None:
                    item["end"] = _month_value(end)
            if item.get("type") == "achievement":
                if not str(item.get("bullet") or "").strip():
                    item["bullet"] = str(item.get("description") or "").strip()
                if item.get("parent_id") not in {r["id"] for r in roles} \
                        and len(roles) == 1:
                    item["parent_id"] = roles[0]["id"]
                skills = item.get("skills")
                if not isinstance(skills, list) or not [
                        s for s in skills if isinstance(s, str) and s.strip()]:
                    item["skills"] = ["Professional experience"]
        positionings = draft.get("positionings")
        achievements = [item for item in evidence if isinstance(item, dict)
                        and item.get("type") == "achievement" and item.get("id")]
        if roles and achievements and (
                not isinstance(positionings, list) or not positionings):
            titles = list(dict.fromkeys(
                str(r["title"]).strip() for r in roles
                if str(r.get("title") or "").strip()))[:8]
            first = roles[0]
            summary = (f"{first.get('title')} at {first.get('company')}."
                       if first.get("title") and first.get("company")
                       else str(achievements[0].get("bullet") or "")[:400])
            draft["positionings"] = [{
                "id": "POS-1", "titles": titles or ["Professional"],
                "summaries": [{"id": "SUM-1", "text": summary,
                               "evidence_ids": [first["id"]]
                               + [a["id"] for a in achievements[:3]]}]}]
    if not isinstance(draft.get("synonyms"), dict):
        draft.pop("synonyms", None)
    return draft



def _extracted_texts(folder):
    target = workspace(folder)
    texts = {}
    for extracted in target.parent.glob("*.txt"):
        try:
            texts[extracted.name[: -len(".txt")]] = extracted.read_text(
                "utf-8", errors="replace")
        except OSError:
            continue
    return texts


def _token_overlap(phrase, text):
    words = {w for w in re.findall(r"[a-z0-9]+", str(phrase).casefold())
             if len(w) > 3}
    if not words:
        return 0.0
    low = text.casefold()
    return sum(w in low for w in words) / len(words)


def salvage_draft(draft, folder, answers=None):
    """Keep every verified fact; drop only what cannot be checked
    (Bit 62). A writer draft used to fail all-or-nothing: one evidence
    item citing the wrong file (easy in a mixed folder), one invented
    number, one bad synonym — and the whole profile was refused with
    "could not be checked". Now: sources are remapped to the document
    whose text actually contains the span, broken items are dropped
    one by one, positionings/synonyms are rebuilt or dropped, and the
    profile is saved whenever a checked role + achievement remain.
    Nothing unverified is kept: compile_profile still has the last word."""
    if not isinstance(draft, dict):
        return draft
    import copy  # noqa: PLC0415

    draft = copy.deepcopy(draft)
    # Overflow cleaning (Bit 72): common model excesses are trimmed/
    # deduped in code, never a reason to lose the whole profile.
    for field, cap in (("name", 100), ("city", 100)):
        if isinstance(draft.get(field), str):
            draft[field] = draft[field].strip()[:cap]
    if isinstance(draft.get("contact"), list):
        draft["contact"] = list(dict.fromkeys(
            str(c).strip()[:200] for c in draft["contact"]
            if str(c).strip()))[:5]
    if isinstance(draft.get("evidence"), list):
        ev = [i for i in draft["evidence"] if isinstance(i, dict)]
        ev.sort(key=lambda i: 0 if i.get("type") in ("role", "achievement") else 1)
        draft["evidence"] = ev[:100]
        for item in draft["evidence"]:
            item.pop("inferred", None)
            for field, cap in (("description", 350), ("bullet", 400),
                               ("source_span", 160), ("title", 100),
                               ("company", 100), ("city", 100)):
                if isinstance(item.get(field), str):
                    item[field] = item[field].strip()[:cap]
            if isinstance(item.get("skills"), list):
                item["skills"] = list(dict.fromkeys(
                    str(x).strip()[:100] for x in item["skills"]
                    if str(x).strip()))[:12] or ["Professional experience"]
            start, end = str(item.get("start") or ""), item.get("end")
            if isinstance(end, str) and re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", start) \
                    and (not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", end) or end < start):
                item["end"] = None
    answers = answers if isinstance(answers, dict) else _answers_data(folder)
    texts = _extracted_texts(folder)
    source_dir = workspace(folder)
    evidence = draft.get("evidence")
    if isinstance(evidence, list):
        seen_ids = {}
        for item in evidence:
            if not isinstance(item, dict):
                continue
            key = str(item.get("id") or "")
            if key in seen_ids:  # duplicate id: rename, keep both facts
                seen_ids[key] += 1
                item["id"] = f"{key}-{seen_ids[key]}"
            elif key:
                seen_ids[key] = 1
            # remap the cited source to the document that contains it
            span = str(item.get("source_span") or item.get("description") or "")
            cited = str(item.get("source") or "")
            cited_score = _token_overlap(span, texts.get(cited, ""))
            if span and cited_score < 0.5 and texts:
                best_name, best_score = max(
                    ((name, _token_overlap(span, text))
                     for name, text in texts.items()),
                    key=lambda pair: pair[1], default=(None, 0))
                if best_name and best_score >= 0.5 and best_score > cited_score:
                    item["source"] = best_name
            if item.get("type") == "role":
                if not str(item.get("city") or "").strip() and answers.get("city"):
                    item["city"] = answers["city"]
                if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])",
                                    str(item.get("start") or "")):
                    found = re.search(r"\b(20[0-3]\d)\b",
                                      str(item.get("description") or "")
                                      + " " + str(item.get("source_span") or ""))
                    if found:
                        item["start"] = f"{found.group(1)}-01"
                if not str(item.get("company") or "").strip():
                    match = re.search(r"\bat\s+([A-Z][\w&.' -]{1,60})",
                                      str(item.get("description") or ""))
                    if match:
                        item["company"] = match.group(1).strip(" .")
    # iterative salvage: compile, drop/repair the named broken piece, retry
    for _ in range(40):
        try:
            compile_profile(draft, source_dir.resolve())
            return draft
        except (ValueError, TypeError) as error:
            message = str(error)
            low = message.casefold()
            evidence = draft.get("evidence")
            evidence = evidence if isinstance(evidence, list) else []
            roles = [i for i in evidence if isinstance(i, dict)
                     and i.get("type") == "role" and i.get("id")]
            changed = False
            # optional packs first: never lose a profile over them
            for pack in ("translations", "role_paragraphs", "synonyms",
                         "personal", "privacy_consent"):
                if pack in draft and (pack in low or "synonym" in low
                                      or "translation" in low
                                      or "paragraph" in low
                                      or "personal" in low
                                      or "privacy" in low):
                    draft.pop(pack, None)
                    changed = True
                    break
            if changed:
                continue
            if "positioning" in low or "summary" in low or "titles" in low:
                draft.pop("positionings", None)
                draft = repair_draft(draft, folder, answers)
                continue
            # an achievement pointing at a missing role joins the first role
            if "reference a role" in low and roles:
                for item in evidence:
                    if isinstance(item, dict) and item.get("type") in (
                            "achievement", "promotion") and item.get(
                            "parent_id") not in {r["id"] for r in roles}:
                        item["parent_id"] = roles[0]["id"]
                        changed = True
                if changed:
                    continue
            # drop the named evidence item (but never the last role or
            # last achievement if a repair could save it)
            named = next((i for i in evidence if isinstance(i, dict)
                          and i.get("id") and str(i["id"]) in message), None)
            if named is not None:
                if named.get("type") == "achievement" and "number" in low:
                    # bullet invented a number: fall back to its own
                    # description, whose numbers are the evidence
                    named["bullet"] = str(named.get("description") or "")[:400]
                    named.pop("variants", None)
                    continue
                last_role = named.get("type") == "role" and len(roles) <= 1
                achievements = [i for i in evidence if isinstance(i, dict)
                                and i.get("type") == "achievement"]
                last_ach = named.get("type") == "achievement" \
                    and len(achievements) <= 1
                if not (last_role or last_ach):
                    evidence.remove(named)
                    draft["evidence"] = evidence
                    continue
            if "duplicate" in low and evidence:
                seen, kept = set(), []
                for item in evidence:
                    key = item.get("id") if isinstance(item, dict) else None
                    if key in seen:
                        continue
                    seen.add(key)
                    kept.append(item)
                if len(kept) != len(evidence):
                    draft["evidence"] = kept
                    continue
            raise
    return draft


def plain_profile_error(error, last_raw=None):
    """A profile-build failure as a plain recovery step (Bit 59): no
    documents, an empty writer answer, a draft with no role/achievement
    and an uncheckable draft are told apart; TASK_FAILED never shows."""
    detail = getattr(error, "detail", "") or str(error or "")
    detail = re.sub(r"^TASK_FAILED:[a-z_]+:\s*", "", detail.strip())
    low = detail.casefold()
    if isinstance(error, (hosts.HostError, hosts.HostLimit)) or re.search(
            r"\b(401|403|429|502|503|529)\b|rate.?limit|usage limit|timed out|"
            r"not (logged|signed) in|invalid api key|oauth|network|dns|"
            r"permission denied|could not be started|not installed|"
            r"stopped to save your writer limit|cancel|did not return a json", low):
        code, words = hosts.classify_error(error)
        return f"{words} ({code})"
    if last_raw is not None and (
            not isinstance(last_raw, dict) or not last_raw
            or not last_raw.get("evidence")):
        return ("The writer returned an empty profile — it found no job "
                "role or achievement in your documents. Add a CV that "
                "shows a job title, company and dates, plus one thing "
                f"you achieved there, then try again — {_MANUAL_HINT}.")
    # the plain messages inputs.compile_profile already writes
    if "type one role and one achievement" in low:
        return detail[:400]
    if "role" in low and "achievement" in low:
        return ("A profile needs a role and at least one achievement, "
                "and the writer could not find both in your documents. "
                "Add a CV that shows a job title, company and dates, "
                f"plus one thing you achieved there — {_MANUAL_HINT}.")
    return ("Visaly could not verify the draft against your documents, "
            "so nothing was saved. Check your CV is readable in "
            f"Documents, then try again — {_MANUAL_HINT}.")


_ROLE_LINE = re.compile(
    r"^(?P<title>[A-Z][A-Za-z&/,'() -]{2,70}?)"
    r"(?:\s+at\s+|\s*[|·—–-]\s*|\s*,\s*)"
    r"(?P<company>[A-Z][A-Za-z0-9&.'() -]{1,60}?)"
    r"(?:\s*[,|·(]\s*|\s+)"
    r"(?P<start>(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{4}|\d{4}(?:-\d{2})?)"
    r"\s*(?:-|–|—|to)\s*"
    r"(?P<end>present|current|now|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{4}|\d{4}(?:-\d{2})?)?",
    re.I)


def deterministic_draft(folder, payload):
    """A no-AI profile draft read straight from the documents (Bit 72).

    When every writer is signed out/limited/unreachable, setup must
    not dead-end: role lines (Title at Company, dates) and the
    achievement bullets under them are parsed in code, checked by
    compile_profile like any draft, and staged for the candidate to
    confirm. Nothing is invented: every line comes from a document.
    Returns the draft dict, or None when no role+achievement parse."""
    answers = payload.get("answers") or {}
    name = str(answers.get("name") or "").strip()
    city = str(answers.get("city") or "").strip()
    email = str(answers.get("email") or "").strip()
    if not name:
        return None
    evidence, roles = [], []
    for source, content in (payload.get("sources") or {}).items():
        current = None
        for raw in str(content).splitlines():
            line = " ".join(raw.split()).strip(" #")
            if not line:
                continue
            match = _ROLE_LINE.match(line)
            if match and not line.startswith("-"):
                start = _month_value(match.group("start"))
                end_raw = (match.group("end") or "").strip()
                end = None if end_raw.casefold() in ("", "present", "current", "now") \
                    else _month_value(end_raw)
                if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", start):
                    continue
                if end and (not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", end)
                            or end < start):
                    end = None
                rid = f"EV-ROLE-{len(roles) + 1:03d}"
                title = match.group("title").strip(" ,|-")[:100]
                company = match.group("company").strip(" ,|-")[:100]
                if not title or not company or title.casefold() == name.casefold():
                    continue
                current = {"id": rid, "type": "role", "title": title,
                           "company": company, "city": city or "—",
                           "start": start, "end": end,
                           "description": f"{title} at {company}."[:350],
                           "source": source, "source_span": line[:160]}
                roles.append(current)
                evidence.append(current)
                continue
            if current and (line.startswith("- ") or line.startswith("•")):
                bullet = line.lstrip("-• ").strip()
                if 20 <= len(bullet) <= 400:
                    evidence.append({
                        "id": f"EV-ACH-{len(evidence) + 1:03d}",
                        "type": "achievement", "parent_id": current["id"],
                        "description": bullet[:350], "bullet": bullet,
                        "skills": ["Professional experience"],
                        "source": source, "source_span": bullet[:160]})
        if roles and any(e["type"] == "achievement" for e in evidence):
            break
    achievements = [e for e in evidence if e["type"] == "achievement"]
    if not roles or not achievements:
        return None
    if not city:
        roles[0]["city"] = "—"
    contact = [c for c in dict.fromkeys((city, email)) if c][:5] or [email or name]
    return {"name": name[:100], "contact": contact, "city": city[:100],
            "evidence": evidence[:100],
            "positionings": [{"id": "POS-1",
                              "titles": list(dict.fromkeys(
                                  r["title"] for r in roles))[:8],
                              "summaries": [{"id": "SUM-1",
                                             "text": f"{roles[0]['title']} at {roles[0]['company']}.",
                                             "evidence_ids": [roles[0]["id"],
                                                              achievements[0]["id"]]}]}],
            "synonyms": {}}


def compile_and_stage(folder: Path, *, host=None, invoker=hosts.invoke, progress=None, cancelled=None) -> dict:
    """Ask the top tier to draft the profile once, validate it in code, and stage it for review.

    Failures leave as plain ValueErrors with the recovery step (Bit 59);
    the raw TASK_FAILED code never reaches setup status or the page."""
    if progress:
        progress("reading-documents")
    payload = compile_payload(folder)
    if progress:
        progress("documents-ready",
                 documents=len(payload.get("documents") or []),
                 characters=sum(len(v) for v in payload["sources"].values()))
    source_dir = workspace(folder)
    settings = policy.load(folder)
    host = host or settings.get("host", "auto")
    try:
        host = (
            hosts.detect_host(host)
            if invoker is hosts.invoke
            else ("claude" if host == "auto" else host)
        )
    except hosts.HostError as error:
        raise ValueError(plain_profile_error(error)) from None
    captured = {}

    def validate(result):
        captured["raw"] = result
        repaired = repair_draft(result, folder, payload.get("answers") or None)
        repaired = salvage_draft(repaired, folder,
                                 payload.get("answers") or None)
        compile_profile(repaired, source_dir.resolve())
        return repaired

    def log(kind, ref, host_name, tier, est_in, est_out, outcome):
        with transaction(folder, create=True) as connection:
            hosts.record(connection, kind, ref, host_name, tier, est_in, est_out, outcome)

    # Bounded wait (Bit 62): one writer call gets 240s, not the generic
    # 300s, and progress/cancel are wired through every attempt.
    config = None
    if invoker is hosts.invoke:
        import copy as _copy  # noqa: PLC0415
        config = _copy.deepcopy(hosts.routing())
        config["limits"]["timeout_seconds"] = 240
    try:
        draft, tier = hosts.ask(
            "compile_profile", payload, validate, host=host,
            ref="onboarding", log=log, invoker=invoker, config=config,
            progress=progress, cancelled=cancelled
        )
    except (hosts.TaskFailed, hosts.HostError, hosts.HostLimit) as error:
        # Writer unavailable (Bit 72): stage a deterministic draft
        # read from the documents for the candidate to check, rather
        # than dead-ending setup. Cancel never falls back.
        code, _words = hosts.classify_error(error)
        draft = None
        if code != "VIS-WRITER-CANCELLED" and not (cancelled and cancelled()):
            try:
                draft = deterministic_draft(folder, payload)
                if draft:
                    compile_profile(draft, source_dir.resolve())
            except (ValueError, TypeError):
                draft = None
        if not draft:
            raise ValueError(
                plain_profile_error(error, captured.get("raw"))) from None
        draft_path = folder / "onboarding" / "profile-draft.json"
        draft_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        draft_path.write_text(
            json.dumps(draft, ensure_ascii=False, indent=2) + "\n", "utf-8")
        with transaction(folder, create=True) as connection:
            staged = workflow.stage(connection, folder, draft_path, source_dir)
        return {**staged, "tier": "local-read", "fallback": code,
                "notice": ("Your writer could not finish, so Visaly read "
                           "this draft straight from your documents. "
                           f"Check it carefully below. ({code})"),
                "next": "Review the file, then: ja candidate confirm --digest"}
    if cancelled and cancelled():
        raise ValueError(plain_profile_error(hosts.HostError("cancelled")))
    draft_path = folder / "onboarding" / "profile-draft.json"
    draft_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    draft_path.write_text(json.dumps(draft, ensure_ascii=False, indent=2) + "\n", "utf-8")
    try:
        with transaction(folder, create=True) as connection:
            staged = workflow.stage(connection, folder, draft_path, source_dir)
    except (ValueError, TypeError) as error:
        raise ValueError(plain_profile_error(error, draft)) from None
    return {**staged, "tier": tier, "next": "Review the file, then: ja candidate confirm --digest"}


def manual_profile(folder: Path, body) -> dict:
    """Stage a profile from one role and one achievement typed by hand
    (Bit 59) — the recovery path when documents or the writer fail.
    The typed words are saved as their own source document, so the
    profile is checked exactly like a writer draft, then shown for
    confirmation the same way."""
    body = body if isinstance(body, dict) else {}
    answers = _answers_data(folder)

    def given(key, fallback=""):
        value = body.get(key)
        return " ".join(value.split()) if isinstance(value, str) \
            and value.strip() else fallback

    title = given("title") or given("role")
    company = given("company")
    achievement = given("achievement") or given("bullet")
    if not title:
        raise ValueError("Write your job title, for example Project Manager.")
    if not company:
        raise ValueError("Write the company or organisation you worked at.")
    if not achievement:
        raise ValueError(
            "Write one thing you achieved in that job, for example "
            "“Cut reporting time by 24% by automating the weekly report”.")
    if len(achievement) > 340:
        raise ValueError("Keep the achievement to one or two short "
                         "sentences (340 characters at most).")
    city = given("city", str(answers.get("city") or ""))
    if not city:
        raise ValueError("Write the city where that job was based.")
    start = _month_value(given("start"))
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", start):
        raise ValueError("Write when the job started, like 2021-06.")
    end_raw = given("end")
    end = None if end_raw.casefold() in ("", "present", "current", "now") \
        else _month_value(end_raw)
    if end is not None and (not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", end)
                            or end < start):
        raise ValueError("Write when the job ended, like 2023-04, or "
                         "leave it empty if you still work there.")
    name = given("name", str(answers.get("name") or ""))
    email = given("email", str(answers.get("email") or ""))
    if not name:
        raise ValueError("Write your name first.")
    if not email:
        raise ValueError("Write your email first.")
    skills_raw = body.get("skills")
    if isinstance(skills_raw, str):
        skills_raw = re.split(r"[,;\n]", skills_raw)
    skills = list(dict.fromkeys(
        " ".join(s.split())[:100] for s in skills_raw
        if isinstance(s, str) and s.strip()))[:8] \
        if isinstance(skills_raw, list) else []
    if not skills:
        skills = ["Professional experience"]
    source_dir = workspace(folder)
    source_name = "manual-profile.txt"
    (source_dir / source_name).write_text(
        f"{name}\n{title} at {company}, {city}, {start} to "
        f"{end or 'present'}.\n- {achievement}\nSkills: "
        f"{', '.join(skills)}\n", "utf-8")
    contact = list(dict.fromkeys(
        c for c in (city, email, given("phone", str(answers.get("phone") or "")),
                    given("linkedin", str(answers.get("linkedin") or "")))
        if c))[:5]
    draft = {
        "name": name[:100], "contact": contact, "city": city[:100],
        "evidence": [
            {"id": "EV-ROLE-001", "type": "role", "title": title[:100],
             "company": company[:100], "city": city[:100], "start": start,
             "end": end,
             "description": f"{title} at {company} in {city}."[:350],
             "source": source_name, "source_span": "Typed by hand"},
            {"id": "EV-ACH-001", "type": "achievement",
             "parent_id": "EV-ROLE-001", "description": achievement,
             "bullet": achievement, "skills": skills,
             "source": source_name, "source_span": "Typed by hand"}],
        "positionings": [{
            "id": "POS-1", "titles": [title[:100]],
            "summaries": [{"id": "SUM-1",
                           "text": given("summary")[:400]
                           or f"{title} at {company}.",
                           "evidence_ids": ["EV-ROLE-001", "EV-ACH-001"]}]}],
        "synonyms": {}}
    if isinstance(answers.get("languages"), dict) and answers["languages"]:
        try:
            draft["languages"] = language_levels(answers["languages"],
                                                 "Languages")
        except (TypeError, ValueError):
            pass  # a bad saved level never blocks the typed profile
    try:
        compile_profile(draft, source_dir.resolve())
    except (ValueError, TypeError):
        # a summary whose numbers are not in the achievement: fall back
        # to the plain title line rather than refusing the whole profile
        draft["positionings"][0]["summaries"][0]["text"] = \
            f"{title} at {company}."
        try:
            compile_profile(draft, source_dir.resolve())
        except (ValueError, TypeError) as error:
            raise ValueError(plain_profile_error(error, draft)) from None
    draft_path = folder / "onboarding" / "profile-draft.json"
    draft_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    draft_path.write_text(json.dumps(draft, ensure_ascii=False, indent=2) + "\n",
                          "utf-8")
    with transaction(folder, create=True) as connection:
        staged = workflow.stage(connection, folder, draft_path, source_dir)
    (folder / "onboarding" / "staged.json").write_text(
        json.dumps({"digest": staged["digest"]}), "utf-8")
    return {**staged, "manual": True}


def readiness(folder: Path) -> dict:
    checks = {}
    with transaction(folder, create=True) as connection:
        revision = workflow.confirmed_profile(connection)
    profile = json.loads(revision["profile_json"]) if revision else {}
    settings = policy.load(folder)
    checks["documents_ingested"] = any((folder / "onboarding").glob("*.txt"))
    checks["answers_recorded"] = (workspace(folder) / ANSWERS_FILE).is_file()
    checks["profile_confirmed"] = bool(revision)
    checks["positioning_available"] = bool(profile.get("positionings"))
    checks["languages_recorded"] = bool(profile.get("languages"))
    checks["auto_submit_consented"] = policy.auto_submit_enabled(folder)
    discovery = settings.get("discovery", {})
    # Job sources: a seeds file, or the employer lists Rolecraft turns into sources (default on).
    checks["discovery_seeds"] = bool(
        discovery.get("seeds") or discovery.get("employer_boards", True)
    )
    missing = [key for key, value in checks.items() if not value]
    return {"ready": not missing, "checks": checks, "missing": missing}
