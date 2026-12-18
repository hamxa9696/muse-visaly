"""One-time onboarding: ingest documents, record answers, compile the profile, check readiness."""

import json
import re
import shutil
import zipfile
from pathlib import Path

from . import hosts, policy, workflow
from .db import transaction
from .inputs import compile_profile, language_levels, text
from .market import skill_root

SUPPORTED = {".pdf", ".docx", ".txt", ".md"}
PER_SOURCE_CHARS = 12_000
TOTAL_CHARS = 80_000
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
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        from pypdf import PdfReader

        pages = PdfReader(path).pages
        if len(pages) > MAX_PAGES:
            raise ValueError("That PDF has too many pages to read safely.")
        return tidy("\n\n".join(page.extract_text() or "" for page in pages))[:MAX_TEXT]
    if suffix == ".docx":
        _check_docx(path)
        return tidy(_docx_text(path))[:MAX_TEXT]
    return tidy(path.read_text("utf-8", errors="replace"))[:MAX_TEXT]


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
        content = extract_text(target / path.name).strip()
        (target.parent / f"{path.name}.txt").write_text(content, "utf-8")
        added.append({"file": path.name, "characters": len(content)})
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
    extracted_files = sorted(target.parent.glob("*.txt"), key=source_priority)
    for extracted in extracted_files:
        name = extracted.name[: -len(".txt")]
        try:
            content = extracted.read_text("utf-8")[: min(PER_SOURCE_CHARS, budget)]
        except OSError:
            continue
        if content.strip():
            sources[name] = content
            budget -= len(content)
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
    sources[ANSWERS_FILE] = answers_path.read_text("utf-8")
    example = json.loads((skill_root() / "references/profile-example.json").read_text("utf-8"))
    try:
        answers = json.loads(sources[ANSWERS_FILE])
    except ValueError:
        answers = {}
    return {"sources": sources,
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


def plain_profile_error(error, last_raw=None):
    """A profile-build failure as a plain recovery step (Bit 59): no
    documents, an empty writer answer, a draft with no role/achievement
    and an uncheckable draft are told apart; TASK_FAILED never shows."""
    if isinstance(error, hosts.HostLimit):
        return ("Your writer's plan has reached its limit. Try again "
                "later, or pick the other writer in the Writer step.")
    detail = getattr(error, "detail", "") or str(error or "")
    detail = re.sub(r"^TASK_FAILED:[a-z_]+:\s*", "", detail.strip())
    low = detail.casefold()
    if re.search(r"log ?in|logged in|sign in|auth", low):
        return ("Your writer is not signed in. Sign in once (Writer "
                "step), then build your profile again.")
    if any(word in low for word in (
            "not installed", "neither the claude nor the codex",
            "urlopen", "connection refused", "timed out", "timeout")):
        return ("No writer is ready to build your profile. Install Codex "
                "or Claude and sign in to it (Writer step), then try "
                f"again — {_MANUAL_HINT}.")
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
    return ("The writer's profile draft could not be checked against "
            "your documents, so nothing was saved. Add a clearer CV "
            "(job title, company, dates and achievement bullets) and "
            f"try again — {_MANUAL_HINT}.")


def compile_and_stage(folder: Path, *, host=None, invoker=hosts.invoke) -> dict:
    """Ask the top tier to draft the profile once, validate it in code, and stage it for review.

    Failures leave as plain ValueErrors with the recovery step (Bit 59);
    the raw TASK_FAILED code never reaches setup status or the page."""
    payload = compile_payload(folder)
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
        compile_profile(repaired, source_dir.resolve())
        return repaired

    def log(kind, ref, host_name, tier, est_in, est_out, outcome):
        with transaction(folder, create=True) as connection:
            hosts.record(connection, kind, ref, host_name, tier, est_in, est_out, outcome)

    try:
        draft, tier = hosts.ask(
            "compile_profile", payload, validate, host=host,
            ref="onboarding", log=log, invoker=invoker
        )
    except (hosts.TaskFailed, hosts.HostError, hosts.HostLimit) as error:
        raise ValueError(
            plain_profile_error(error, captured.get("raw"))) from None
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
