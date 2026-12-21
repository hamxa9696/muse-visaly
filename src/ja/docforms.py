"""Non-web forms (Muse Visaly Bit 14): PDF, DOCX and apply-by-email.

The same rules as a web form, beyond web pages. Every field a document
asks is inventoried and dispositioned — filled and read back, or parked
with a plain reason — through the Bit 2 ledger reconciliation, so a
document is only called filled when no required field is unaccounted
for. The worker answers first (bank, rules, paraphrase, learned
structure, via screening.resolve); the AI is only the backup for what
the worker cannot decide, exactly as on a web form.

Boundaries, unchanged and stricter where a document is signed:
sensitive, legal, declaration, consent and signature fields always
park for the candidate — Visaly never signs, never forges a signature,
never ticks a declaration. Originals are never touched: a filled copy
is written beside the candidate's data with a clear name, for the
candidate to review. Nothing is submitted and no email is sent; an
email application is composed as a draft (.eml) the candidate opens,
checks and sends themselves.

Encrypted PDFs park (Visaly never asks for or types a password).
Scanned/image-only PDFs park as unreadable — no OCR download is
justified on an 8 GB machine for this; the candidate is told plainly.
Dependencies are the ones already shipped for rendering (pypdf,
python-docx, both in the optional render extra); when they are missing
the document parks with the reason instead of failing.
"""

import json
import logging
import re
import zipfile
from email.message import EmailMessage
from pathlib import Path

from . import adjacent, ledger, screening, values
from .portal import input_key

log = logging.getLogger(__name__)

SIGNATURE = re.compile(
    r"signature|sign (below|here|and date)|signed by|e-?sign\b", re.IGNORECASE)
LEGAL = re.compile(
    r"declaration|declare|i (agree|confirm|understand|acknowledge|certify|"
    r"accept|consent|declare)|agree to|consent to|consent|acknowledg|"
    r"certif|terms and conditions|terms of (use|service)|criminal|convict|"
    r"legal(ly)? (agree|confirm|declare|binding)|initials?\b|"
    r"sign(ature|ed)? (below|here|and date)|e-?sign", re.IGNORECASE)
# Park variants (H12): the same candidate-only things in a document's own
# words or field names ("BankAccountNumber", "OTP_code", "I_Agree").
PARK_VARIANTS = re.compile(
    r"\b(bank|sort code|iban|routing|account (number|holder)|payment|"
    r"card number|credit card|debit card|cvv|tax (code|id|number)|"
    r"national insurance|social security|passport (number|no)|"
    r"national id|share code|date of birth|birth date|dob|"
    r"assessment|test|coding|work sample|case study|exam|quiz)\b",
    re.IGNORECASE)
PLACEHOLDER = re.compile(
    r"\{\{\s*([^{}]{2,120}?)\s*\}\}|\[\s*([A-Za-z][^\[\]]{1,80}?)\s*\]|"
    r"_{4,}|(?<=\s)X{3,}(?=\s|$)")
BLANK = re.compile(r"^[\s_.\-–—]*$")


def _humanise(name):
    text = re.sub(r"[_\-.]+", " ", str(name or ""))
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:1].upper() + text[1:] if text else "Untitled field"


def park_reason(field):
    """Why this field is the candidate's alone, or '' if Visaly may fill it."""
    label = screening._spaced_words(str(field.get("label") or ""))
    section = screening._spaced_words(str(field.get("section") or ""))
    if screening.never_touch(label, field):
        return screening.NEVER_TOUCH_WHY
    adjacent_why = adjacent.park_reason(
        {**field, "label": label, "section": section},
        adjacent.classify(section, [label]))
    if adjacent_why:
        return adjacent_why
    if field.get("type") == "signature" or SIGNATURE.search(label):
        return "signature: only you can sign this — Visaly never signs for you"
    if screening.another_person(label, section):
        return screening.ANOTHER_PERSON_WHY
    if screening.automation_check(label, field.get("options")):
        return ("a question about who is filling this in: only you can "
                "answer it")
    if PARK_VARIANTS.search(label) or PARK_VARIANTS.search(section):
        return ("sensitive details (bank, payment, identity or an "
                "assessment): type these yourself — Visaly never fills, "
                "keeps or shares them")
    if screening.sensitive_category(input_key(label)):
        return ("a personal/diversity question: yours to answer on this "
                "document, never filled or kept by Visaly")
    if LEGAL.search(label) or LEGAL.search(section):
        return ("a legal declaration or consent: read it and answer it "
                "yourself — Visaly never agrees or declares for you")
    if field.get("readonly"):
        return "this field is locked in the document: check it yourself"
    return ""


def _resolve_fields(fields, facts, *, host=None, invoker=None):
    """Worker first, AI backup (screening.resolve), with document parks
    taken out before anything is asked. Returns (answers_by_id, report,
    parked_by_id). Duplicate labels share one answer, as on a web form;
    each duplicate is still dispositioned separately in the ledger."""
    parked, ask = {}, []
    contexts = {}
    for field in fields:
        contexts.setdefault(input_key(field["label"]), set()).add((
            input_key(field.get("section") or ""), field.get("type"),
            tuple(input_key(o) for o in field.get("options") or [])))
    for field in fields:
        reason = park_reason(field)
        if not reason and len(contexts.get(input_key(field["label"]), ())) > 1:
            reason = ("the same question words in a different part of the "
                      "document: only you can say whether it asks the "
                      "same thing")
        if reason:
            parked[field["id"]] = reason
        else:
            ask.append(field)
    # resolve() speaks web field types: a tick box becomes a Yes/No
    # choice, a date box a text box (formatted on the way back), a
    # multi-choice its options.
    spoken = []
    for field in ask:
        spoken.append({
            "label": field["label"],
            "type": {"checkbox": "radio", "date": "text",
                     "choice": "radio", "multi": "select"}.get(
                         field["type"], field["type"]),
            "required": bool(field.get("required")),
            "options": field.get("options") or (
                ["Yes", "No"] if field["type"] == "checkbox" else []),
            "section": field.get("section") or "",
        })
    answers, report = screening.resolve(
        spoken, facts, host=host,
        invoker=invoker or screening.hosts.invoke)
    by_id = {}
    for field in ask:
        value = answers.get(field["label"])
        if value in (None, ""):
            continue
        value = str(value)
        if field["type"] == "date":
            value = values.format_date(value, label=field["label"]) or value
        elif re.search(r"salary|pay\b|compensation", field["label"], re.IGNORECASE):
            amount = values.parse_amount(value)
            if amount:
                value = values.format_salary(amount)
        by_id[field["id"]] = value
    reasons = {item["label"]: item.get("why") or item.get("reason") or ""
               for item in report.get("parked") or []}
    for field in ask:
        if field["id"] not in by_id:
            parked[field["id"]] = (
                reasons.get(field["label"])
                or "Visaly does not know this answer yet: fill it in yourself")
    return by_id, report, parked


def accounting(fields, filled_ids, parked):
    """Bit 2 ledger over document fields: every field dispositioned,
    filled only counted when read back from the written copy."""
    entries = []
    for field in fields:
        entry = {
            "id": field["id"], "label": field["label"],
            "type": field["type"], "required": bool(field.get("required")),
            "question": True,
            "filled": field["id"] in filled_ids,
            "value_present": field["id"] in filled_ids,
        }
        if field["id"] in parked:
            entry["parked_reason"] = parked[field["id"]]
            if "signature" in parked[field["id"]]:
                entry["signature"] = True
        entries.append(entry)
    # One inventory, honestly: a document has no accessibility tree or
    # tab order to disagree with, so the same reading is reconciled
    # under all three names rather than inventing disagreement.
    result = ledger.reconcile({source: entries for source in ledger.SOURCES})
    result["fields"] = [
        {"id": e["identity"].removeprefix("id:"), "label": e["label"],
         "type": e["type"], "required": e["required"],
         "disposition": e["disposition"], "reason": e["reason"]}
        for e in result["entries"]]
    return result


def _output_path(source, folder, suffix):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    stem = Path(source).stem
    out = folder / f"{stem} — filled by Visaly (check before sending){suffix}"
    count = 2
    while out.exists():
        out = folder / (f"{stem} — filled by Visaly (check before sending)"
                        f" {count}{suffix}")
        count += 1
    return out


def facts_for(folder, app_id=None):
    """Candidate facts for a document: full profile/job for an
    application, else the standing onboarding answers."""
    folder = Path(folder)
    if app_id:
        from .db import transaction

        with transaction(folder) as connection:
            row = connection.execute(
                "SELECT j.job_json, p.profile_json FROM applications a "
                "JOIN jobs j ON j.id = a.job_id "
                "JOIN profile_revisions p ON p.digest = a.profile_digest "
                "WHERE a.id = ?", (app_id,)).fetchone()
        if row is None:
            raise ValueError(f"No application {app_id} in your data.")
        facts = screening.Facts(folder, json.loads(row["profile_json"]),
                                json.loads(row["job_json"]),
                                screening.letter_text(folder, app_id))
        facts.cv_summary = screening.cv_summary(folder, app_id)
        return facts
    return screening.Facts(folder, {}, {})


# ---------------------------------------------------------------- PDF

def _pdf_fields(reader):
    fields = []
    raw = reader.get_fields() or {}
    for name, field in raw.items():
        kind = str(field.get("/FT") or "")
        flags = int(field.get("/Ff") or 0)
        label = str(field.get("/TU") or "").strip() or _humanise(name)
        options = []
        for option in field.get("/Opt") or []:
            options.append(str(option[1] if isinstance(option, (list, tuple))
                               else option))
        ftype = {"/Tx": "textarea" if flags & (1 << 12) else "text",
                 "/Ch": "multi" if flags & (1 << 21) else "select",
                 "/Btn": "checkbox", "/Sig": "signature"}.get(kind, "text")
        if kind == "/Btn" and flags & (1 << 15):  # radio group
            ftype = "choice"
            states = field.get("/_States_") or field.get("/_states_") or []
            options = [str(s).lstrip("/") for s in states
                       if str(s).lstrip("/") not in ("Off", "")]
        if re.search(r"\bdate\b|available from|start date", label, re.IGNORECASE) \
                and ftype == "text":
            ftype = "date"
        fields.append({
            "id": name, "label": label, "type": ftype,
            "required": bool(flags & 2), "readonly": bool(flags & 1),
            "options": options, "comb": bool(flags & (1 << 24)),
            "max_chars": int(field.get("/MaxLen") or 0) or None,
            "value": field.get("/V"),
        })
    return fields


MAX_DOCUMENT = 50_000_000
MAX_PAGES = 500


def _oversize(path):
    try:
        return Path(path).stat().st_size > MAX_DOCUMENT
    except OSError:
        return True


def inspect_pdf(path):
    """Fields in a PDF, or a plain park for the whole document."""
    try:
        from pypdf import PdfReader
    except ImportError:
        return {"kind": "pdf", "fields": [], "parked_document":
                "the PDF part of Visaly is not installed on this computer"}
    if _oversize(path):
        return {"kind": "pdf", "fields": [], "parked_document":
                "this PDF is too large for Visaly to read safely"}
    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            return {"kind": "pdf", "fields": [], "parked_document":
                    "this PDF is password-protected: open it yourself and "
                    "save an unlocked copy — Visaly never handles passwords"}
        if len(reader.pages) > MAX_PAGES:
            return {"kind": "pdf", "fields": [], "parked_document":
                    "this PDF has too many pages for Visaly to read safely"}
        fields = _pdf_fields(reader)
    except Exception as error:  # noqa: BLE001 - a broken PDF parks, never crashes
        return {"kind": "pdf", "fields": [], "parked_document":
                f"Visaly could not read this PDF ({type(error).__name__})"}
    if not fields:
        text = ""
        try:
            text = "".join(page.extract_text() or "" for page in reader.pages)
        except Exception as error:  # noqa: BLE001 - unreadable is the finding
            log.warning("PDF text unreadable: %s", error)
        why = ("this looks like a scanned/image-only PDF with no fillable "
               "fields: it needs your eyes (Visaly does not guess at scans)"
               if len(text.strip()) < 40 else
               "this PDF has no fillable fields: it is a document to read, "
               "not a form Visaly can fill")
        return {"kind": "pdf", "fields": [], "parked_document": why}
    return {"kind": "pdf", "fields": fields, "parked_document": ""}


def fill_pdf(path, facts, *, out_dir, host=None, invoker=None):
    """Fill a copy of a PDF AcroForm; read every value back from the
    written copy before calling it filled. Original untouched."""
    from pypdf import PdfReader, PdfWriter

    seen = inspect_pdf(path)
    fields = seen["fields"]
    if seen["parked_document"]:
        return {"kind": "pdf", "output": "", "sent": False,
                "parked_document": seen["parked_document"],
                "ledger": accounting([], set(), {})}
    answers, report, parked = _resolve_fields(
        fields, facts, host=host, invoker=invoker)
    reader = PdfReader(str(path))
    writer = PdfWriter()
    writer.append(reader)
    by_id = {f["id"]: f for f in fields}
    values_by_name = {}
    for fid, value in answers.items():
        field = by_id[fid]
        if field["type"] == "checkbox":
            on = _checkbox_on_state(reader, fid)
            values_by_name[fid] = on if value.strip().lower() in (
                "yes", "true", "on", "1") else "/Off"
        elif field["type"] == "choice":
            values_by_name[fid] = "/" + value.lstrip("/")
        elif field["type"] == "multi":
            values_by_name[fid] = [part.strip() for part in
                                   re.split(r"[,;]", value) if part.strip()]
        else:
            if field.get("max_chars"):
                value = value[:field["max_chars"]]
            values_by_name[fid] = value
    for page in writer.pages:
        writer.update_page_form_field_values(
            page, values_by_name, auto_regenerate=True)
    out = _output_path(path, out_dir, ".pdf")
    with out.open("wb") as handle:
        writer.write(handle)
    # read back from the written copy: only what held counts as filled
    held = set()
    back = {f["id"]: f for f in _pdf_fields(PdfReader(str(out)))}
    for fid, value in answers.items():
        got = back.get(fid, {}).get("value")
        if by_id[fid]["type"] in ("checkbox", "choice"):
            ok = str(got or "").lstrip("/") == str(
                values_by_name[fid]).lstrip("/")
        elif by_id[fid]["type"] == "multi":
            ok = sorted(str(g) for g in (got or [])) == sorted(
                values_by_name[fid])
        else:
            ok = str(got or "") == str(values_by_name[fid])
        if ok:
            held.add(fid)
        else:
            parked[fid] = ("Visaly wrote this but the PDF did not keep it: "
                           "fill it in yourself")
    return {"kind": "pdf", "output": str(out), "sent": False,
            "parked_document": "", "report": _report(report),
            "ledger": accounting(fields, held, parked)}


def _checkbox_on_state(reader, name):
    field = (reader.get_fields() or {}).get(name) or {}
    for state in field.get("/_States_") or field.get("/_states_") or []:
        if str(state).lstrip("/") not in ("Off", ""):
            return str(state) if str(state).startswith("/") else "/" + str(state)
    return "/Yes"


def _report(report):
    return {key: report.get(key, 0)
            for key in ("bank", "rules", "model", "paraphrase")}


# --------------------------------------------------------------- DOCX

def _docx_cells(document):
    """(label, cell) pairs from form tables: a label cell beside a
    blank/placeholder answer cell, the shape employers actually send."""
    pairs = []
    for table in document.tables:
        for row in table.rows:
            cells = row.cells
            for index in range(len(cells) - 1):
                label = cells[index].text.strip().rstrip(":*").strip()
                answer = cells[index + 1].text.strip()
                if label and len(label) <= 120 and (
                        BLANK.match(answer) or PLACEHOLDER.search(answer)):
                    pairs.append((label, cells[index + 1]))
    return pairs


def _docx_placeholders(document):
    found = []
    for paragraph in document.paragraphs:
        for match in PLACEHOLDER.finditer(paragraph.text):
            label = (match.group(1) or match.group(2) or "").strip()
            if label and not re.fullmatch(r"[_\sX]+", label):
                found.append((label, paragraph, match.group(0)))
    return found


def _docx_content_controls(document):
    """Structured document tags (w:sdt) with a title/alias: Word's own
    form fields. Returns (label, element) pairs."""
    from docx.oxml.ns import qn

    controls = []
    for sdt in document.element.body.iter(qn("w:sdt")):
        alias = sdt.find(f"{qn('w:sdtPr')}/{qn('w:alias')}")
        tag = sdt.find(f"{qn('w:sdtPr')}/{qn('w:tag')}")
        label = ""
        for node in (alias, tag):
            if node is not None:
                label = node.get(qn("w:val")) or ""
                if label:
                    break
        if label:
            controls.append((_humanise(label), sdt))
    return controls


def inspect_docx(path):
    try:
        from docx import Document
    except ImportError:
        return {"kind": "docx", "fields": [], "parked_document":
                "the Word part of Visaly is not installed on this computer"}
    if _oversize(path):
        return {"kind": "docx", "fields": [], "parked_document":
                "this Word document is too large for Visaly to read safely"}
    try:
        with zipfile.ZipFile(path) as book:  # zip-bomb guard (Bit 27)
            infos = book.infolist()
        if len(infos) > 2000 or sum(i.file_size for i in infos) > 100_000_000:
            return {"kind": "docx", "fields": [], "parked_document":
                    "this Word document expands too far to read safely"}
        document = Document(str(path))
    except Exception as error:  # noqa: BLE001
        return {"kind": "docx", "fields": [], "parked_document":
                f"Visaly could not read this Word document "
                f"({type(error).__name__})"}
    fields = []
    for index, (label, _cell) in enumerate(_docx_cells(document)):
        fields.append({"id": f"table:{index}", "label": label,
                       "type": "date" if re.search(r"\bdate\b", label, re.IGNORECASE)
                       else "text", "required": True, "options": []})
    for index, (label, _para, _token) in enumerate(
            _docx_placeholders(document)):
        fields.append({"id": f"placeholder:{index}", "label": label,
                       "type": "text", "required": True, "options": []})
    for index, (label, _sdt) in enumerate(_docx_content_controls(document)):
        fields.append({"id": f"control:{index}", "label": label,
                       "type": "text", "required": True, "options": []})
    if not fields:
        return {"kind": "docx", "fields": [], "parked_document":
                "no form fields, table blanks or placeholders found in this "
                "Word document: it reads as a document, not a form"}
    return {"kind": "docx", "fields": fields, "parked_document": ""}


def _set_cell_text(cell, value):
    """Write into the answer cell keeping its first run's formatting."""
    paragraphs = cell.paragraphs
    if not paragraphs:
        cell.text = value
        return
    paragraph = paragraphs[0]
    if paragraph.runs:
        paragraph.runs[0].text = value
        for run in paragraph.runs[1:]:
            run.text = ""
    else:
        paragraph.add_run(value)
    for extra in paragraphs[1:]:
        for run in extra.runs:
            run.text = ""


def fill_docx(path, facts, *, out_dir, host=None, invoker=None):
    from docx import Document
    from docx.oxml.ns import qn

    seen = inspect_docx(path)
    fields = seen["fields"]
    if seen["parked_document"]:
        return {"kind": "docx", "output": "", "sent": False,
                "parked_document": seen["parked_document"],
                "ledger": accounting([], set(), {})}
    answers, report, parked = _resolve_fields(
        fields, facts, host=host, invoker=invoker)
    document = Document(str(path))
    cells = _docx_cells(document)
    placeholders = _docx_placeholders(document)
    controls = _docx_content_controls(document)
    for fid, value in answers.items():
        kind, _, index = fid.partition(":")
        index = int(index)
        if kind == "table":
            _set_cell_text(cells[index][1], value)
        elif kind == "placeholder":
            _label, paragraph, token = placeholders[index]
            for run in paragraph.runs:
                if token in run.text:
                    run.text = run.text.replace(token, value, 1)
                    break
            else:  # placeholder split across runs: rebuild the paragraph
                style = paragraph.runs[0].style if paragraph.runs else None
                paragraph.text = paragraph.text.replace(token, value, 1)
                if style is not None and paragraph.runs:
                    paragraph.runs[0].style = style
        elif kind == "control":
            content = controls[index][1].find(qn("w:sdtContent"))
            texts = list(content.iter(qn("w:t"))) if content is not None else []
            if texts:
                texts[0].text = value
                for extra in texts[1:]:
                    extra.text = ""
    out = _output_path(path, out_dir, ".docx")
    document.save(str(out))
    # read back: the value must be in the written copy's own text
    back = Document(str(out))
    haystack = "\n".join(
        [p.text for p in back.paragraphs]
        + [cell.text for table in back.tables
           for row in table.rows for cell in row.cells]
        + [node.text or "" for node in back.element.body.iter(qn("w:t"))])
    held = set()
    for fid, value in answers.items():
        if value and value in haystack:
            held.add(fid)
        else:
            parked[fid] = ("Visaly wrote this but the document did not keep "
                           "it: fill it in yourself")
    return {"kind": "docx", "output": str(out), "sent": False,
            "parked_document": "", "report": _report(report),
            "ledger": accounting(fields, held, parked)}


# -------------------------------------------------------- email apply

QUESTION_LINE = re.compile(
    r"^\s*(?:\d{1,2}[.)]|[-*•])\s+(.{4,200}\?)\s*$|^\s*(.{4,200}\?)\s*$")


def parse_email_questions(text):
    """Questions an apply-by-email posting asks in its body: numbered,
    bulleted or bare lines ending in a question mark. Duplicates kept
    once; lines that are really instructions to send documents are not
    questions for the answer bank."""
    questions, seen = [], set()
    for line in str(text or "").splitlines():
        match = QUESTION_LINE.match(line)
        if not match:
            continue
        question = (match.group(1) or match.group(2) or "").strip()
        key = input_key(question)
        if not key or key in seen:
            continue
        if re.search(r"send|attach|email (us|your)|apply by", question, re.IGNORECASE):
            continue
        seen.add(key)
        questions.append(question)
    return questions


def email_draft(facts, *, to, subject, questions_text="", body="",
                attachments=(), out_dir, host=None, invoker=None):
    """Compose an application email as a draft file (.eml) with the
    posting's questions answered under it and documents attached.
    Never sent: the candidate opens, checks and sends it themselves."""
    questions = parse_email_questions(questions_text)
    fields = [{"id": f"q:{index}", "label": question, "type": "textarea",
               "required": True, "options": []}
              for index, question in enumerate(questions)]
    answers, report, parked = _resolve_fields(
        fields, facts, host=host, invoker=invoker)
    lines = [body.strip()] if body.strip() else []
    if questions:
        lines.append("")
        for field in fields:
            lines.append(field["label"])
            lines.append(answers.get(field["id"])
                         or "[Left for you — Visaly could not answer this]")
            lines.append("")
    message = EmailMessage()
    message["To"] = to
    message["Subject"] = subject
    message["X-Visaly-Draft"] = "composed by Visaly; check and send it yourself"
    message.set_content("\n".join(lines).strip() + "\n")
    attached = []
    for attachment in attachments:
        path = Path(attachment)
        if not path.is_file():
            raise ValueError(f"Attachment not found: {path}")
        maintype, _, subtype = (
            "application/pdf" if path.suffix.lower() == ".pdf" else
            "application/vnd.openxmlformats-officedocument."
            "wordprocessingml.document" if path.suffix.lower() == ".docx"
            else "application/octet-stream").partition("/")
        message.add_attachment(path.read_bytes(), maintype=maintype,
                               subtype=subtype, filename=path.name)
        attached.append(path.name)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "Application email — draft, check before sending.eml"
    count = 2
    while out.exists():
        out = out_dir / (f"Application email — draft, check before "
                         f"sending {count}.eml")
        count += 1
    out.write_bytes(bytes(message))
    held = {fid for fid in answers}
    return {"kind": "email", "output": str(out), "sent": False,
            "attachments": attached, "report": _report(report),
            "ledger": accounting(fields, held, parked)}


def fill_document(path, facts, *, out_dir, host=None, invoker=None):
    suffix = Path(path).suffix.lower()
    if suffix == ".pdf":
        return fill_pdf(path, facts, out_dir=out_dir, host=host,
                        invoker=invoker)
    if suffix == ".docx":
        return fill_docx(path, facts, out_dir=out_dir, host=host,
                         invoker=invoker)
    return {"kind": suffix.lstrip("."), "output": "", "sent": False,
            "parked_document": "Visaly fills PDF and Word (.docx) forms; "
                               "this file type is left for you",
            "ledger": accounting([], set(), {})}
