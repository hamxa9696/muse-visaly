"""Downloads, print copies, clipboard and autofill conflicts (Bit 24).

The browser worker's last mile, with the same truth rules as filling:

- confirmation / offer / application-copy downloads are captured into the
  candidate's own ``documents/`` folder under a safe name, only for known
  document types, size-capped, magic-byte checked where the format has a
  signature, and never executed or opened by Visaly. Executables and
  unknown types are refused and parked in plain words;
- a print-to-PDF review/confirmation copy is saved the same way where the
  browser allows it; failure parks plainly and never blocks the outcome;
- answers the candidate pasted are theirs: paste is a candidate edit,
  never overwritten by a later round, and a copyable summary is only ever
  produced by the candidate's own action (this module builds the text;
  nothing writes the clipboard by itself);
- values the browser's own autofill put in a box have unknown provenance:
  they are flagged for the trust check, never silently claimed as the
  candidate's or Visaly's, and a conflict reconciles in the candidate's
  favour — what is already in the box stays. Password-manager overlays
  are never interacted with: no credential surface is clicked, read or
  dismissed by Visaly.
"""

import hashlib
import os
import secrets
import re
from pathlib import Path
from urllib.parse import unquote

MAX_BYTES = 25 * 1024 * 1024  # a confirmation/offer copy, never a payload
ALLOWED = {
    ".pdf": ("application/pdf", b"%PDF-"),
    ".docx": ("application/vnd.openxmlformats-officedocument."
              "wordprocessingml.document", b"PK\x03\x04"),
    ".doc": ("application/msword", b"\xd0\xcf\x11\xe0"),
    ".odt": ("application/vnd.oasis.opendocument.text", b"PK\x03\x04"),
    ".rtf": ("application/rtf", b"{\\rtf"),
    ".txt": ("text/plain", None),
    ".md": ("text/markdown", None),
    ".csv": ("text/csv", None),
    ".png": ("image/png", b"\x89PNG\r\n\x1a\n"),
    ".jpg": ("image/jpeg", b"\xff\xd8\xff"),
    ".jpeg": ("image/jpeg", b"\xff\xd8\xff"),
}
EXECUTABLE = {
    ".exe", ".msi", ".dmg", ".pkg", ".app", ".bat", ".cmd", ".sh", ".ps1",
    ".vbs", ".js", ".jse", ".wsf", ".scr", ".com", ".jar", ".apk", ".deb",
    ".rpm", ".bin", ".run", ".dll", ".so", ".dylib", ".zip", ".rar", ".7z",
    ".tar", ".gz", ".html", ".htm", ".svg", ".xml",
}
KINDS = {
    "confirmation": "Application confirmation",
    "offer": "Offer letter",
    "application-copy": "Application copy",
    "review-copy": "Review copy",
    "document": "Document",
}
_LABEL_KIND = (
    ("offer", re.compile(r"offer (letter|document)|download.*offer", re.I)),
    ("confirmation", re.compile(
        r"confirmation|receipt|acknowledg", re.I)),
    ("application-copy", re.compile(
        r"copy of (your )?application|application (copy|summary|pdf)|"
        r"download (your )?application", re.I)),
    ("review-copy", re.compile(r"print|review copy|save as pdf", re.I)),
)
_DOWNLOAD_WORDS = re.compile(
    r"download|save (a |your )?copy|print|export|get (your )?(copy|pdf|"
    r"confirmation|receipt|offer)", re.I)
_UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')
_RESERVED = {"con", "prn", "aux", "nul",
             *(f"com{i}" for i in range(1, 10)),
             *(f"lpt{i}" for i in range(1, 10))}


def kind_of(label="", href=""):
    text = f"{label} {href}"
    for kind, pattern in _LABEL_KIND:
        if pattern.search(text):
            return kind
    return "document"


_CONSEQUENTIAL = re.compile(
    r"\b(submit|send|apply|register|pay|payment|checkout|delete|withdraw|"
    r"confirm|agree|consent|accept|declare|certify|acknowledge|continue|"
    r"proceed|next|finish|complete|authori[sz]e|book|schedule|cancel|"
    r"remove|upload|attach)\b|sign in|log in|sign up|"
    r"\bsign(ature)?\b",
    re.IGNORECASE)


def is_download_control(label="", href="", download_attr=False):
    """A control Visaly may press to capture a copy: it names a download,
    print or copy, or carries the download attribute. Never a submit,
    sign-in or payment control in disguise, and never a consequential
    label wearing download words (M9): "Download and submit", "Save a
    copy and confirm", "Print and accept the offer" are not downloads,
    whatever attribute they carry."""
    text = str(label or "")
    if _CONSEQUENTIAL.search(text):
        return False
    if re.match(r"\s*(javascript|data|vbscript):", str(href or ""), re.I):
        return False
    if download_attr:
        return True
    return bool(_DOWNLOAD_WORDS.search(text))


def safe_filename(suggested="", *, kind="document", company="", title="",
                  suffix=""):
    """A name that cannot escape documents/: no path, no traversal, no
    reserved device name, bounded length, known suffix only."""
    raw = unquote(str(suggested or "")).replace("\\", "/").rsplit("/", 1)[-1]
    stem, dot, ext = raw.rpartition(".")
    ext = ("." + ext.lower()) if dot and len(ext) <= 8 else ""
    if suffix:
        ext = suffix.lower() if suffix.startswith(".") else "." + suffix.lower()
    if ext not in ALLOWED:
        ext = ".pdf" if ext in ("", ".pdf") else ext
    base = _UNSAFE.sub(" ", stem if dot else raw)
    base = " ".join(base.split()).strip(" .-")
    if not base or base.lower() in _RESERVED:
        parts = [KINDS.get(kind, "Document"),
                 " ".join(_UNSAFE.sub(" ", str(company or "")).split()),
                 " ".join(_UNSAFE.sub(" ", str(title or "")).split())]
        base = " - ".join(p for p in parts if p)
    base = base[:110].rstrip(" .-") or KINDS.get(kind, "Document")
    if base.lower() in _RESERVED:
        base += " copy"
    return base + ext


def decide(suggested="", *, size=None, content_type=""):
    """(ok, plain reason). Executables and unknown types never download;
    a declared size over the cap parks before any bytes move."""
    raw = unquote(str(suggested or "")).replace("\\", "/").rsplit("/", 1)[-1]
    ext = Path(raw).suffix.lower()
    if ext in EXECUTABLE:
        return False, ("the site offered a program or archive file, so "
                       "Visaly did not download it")
    if ext and ext not in ALLOWED:
        return False, (f"the site offered a {ext} file, which is not a "
                       "document type Visaly keeps, so it was not downloaded")
    if size is not None and int(size) > MAX_BYTES:
        return False, ("the copy the site offered is larger than 25 MB, "
                       "so Visaly did not download it")
    ctype = str(content_type or "").split(";")[0].strip().lower()
    if ctype and ext in ALLOWED and ctype not in (
            ALLOWED[ext][0], "application/octet-stream",
            "binary/octet-stream"):
        return False, ("the file the site sent does not match the document "
                       "type it claimed, so Visaly did not keep it")
    return True, ""


def _magic_ok(ext, head):
    magic = ALLOWED.get(ext, (None, None))[1]
    return magic is None or head.startswith(magic)


def save(folder, data, suggested="", *, kind="document", company="",
         title="", content_type=""):
    """Keep downloaded bytes in documents/. Returns a record dict, or
    raises ValueError with the plain park reason. Never executes,
    never overwrites a different file, owner-only permissions."""
    if data is None:
        raise ValueError("the download did not arrive, so no copy was kept; "
                         "download it yourself from the site if you need it")
    ok, reason = decide(suggested, size=len(data), content_type=content_type)
    if not ok:
        raise ValueError(reason)
    name = safe_filename(suggested, kind=kind, company=company, title=title)
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED:
        raise ValueError("the site offered a file type Visaly does not "
                         "keep, so it was not downloaded")
    if not _magic_ok(ext, bytes(data[:16])):
        raise ValueError("the file the site sent is not really the document "
                         "type it claimed, so Visaly did not keep it")
    documents = Path(folder) / "documents"
    documents.mkdir(mode=0o700, parents=True, exist_ok=True)
    digest = hashlib.sha256(data).hexdigest()
    # Never overwrite a different file — not even the digest-named
    # one (a planted/colliding file there used to be replaced), and
    # not one that appears between the check and the write: the
    # final link is exclusive, and a taken name moves to the next.
    candidates = [documents / name,
                  documents / f"{Path(name).stem} ({digest[:8]}){ext}"]
    candidates += [documents / f"{Path(name).stem} ({digest[:8]}-{n}){ext}"
                   for n in range(2, 100)]
    tmp = documents / f".{name}.{os.getpid()}.{secrets.token_hex(6)}.part"
    try:
        fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        tmp.write_bytes(data)  # unique name, owner-only mode kept
        target = None
        for candidate in candidates:
            try:
                os.link(tmp, candidate)
                target = candidate
                break
            except FileExistsError:
                if hashlib.sha256(candidate.read_bytes()).hexdigest() == digest:
                    tmp.unlink(missing_ok=True)
                    return {"file": str(candidate), "name": candidate.name,
                            "kind": kind, "bytes": len(data),
                            "sha256": digest, "already": True}
                continue
        if target is None:
            raise OSError("every name for this copy is taken")
    except OSError as error:
        # Disk full / permission: park in plain words, leave no partial
        # file behind that a later run could mistake for the copy.
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise ValueError(
            "there was not enough space on your computer to keep this "
            "copy, so Visaly did not save it; free some disk space and "
            "download it yourself from the site if you need it") from error
    tmp.unlink(missing_ok=True)
    return {"file": str(target), "name": target.name, "kind": kind,
            "bytes": len(data), "sha256": digest, "already": False}


def save_file(folder, source, suggested="", **kw):
    """save() for a browser download already landed in a temp file.
    The source is read, never run, and left for the browser to clean."""
    source = Path(source)
    if not source.is_file():
        raise ValueError("the download did not arrive, so no copy was kept; "
                         "download it yourself from the site if you need it")
    if source.stat().st_size > MAX_BYTES:
        raise ValueError("the copy the site offered is larger than 25 MB, "
                         "so Visaly did not download it")
    return save(folder, source.read_bytes(),
                suggested or source.name, **kw)


def print_copy(folder, pdf_bytes, *, company="", title=""):
    """A print-to-PDF review/confirmation copy, kept like a download."""
    return save(folder, pdf_bytes, "", kind="review-copy",
                company=company, title=title,
                content_type="application/pdf")


# ------------------------------------------------------- clipboard/autofill

def copy_summary(answers, *, company="", title=""):
    """Plain text the candidate may copy themselves. Building it never
    touches the clipboard; only the candidate's own copy action does.
    Passwords/codes are never included."""
    secret = re.compile(r"password|passcode|\botp\b|one[- ]time|"
                        r"verification code|security code|captcha|\bcvv\b|"
                        r"\bpin\b", re.I)
    lines = []
    head = " - ".join(p for p in (company, title) if p)
    if head:
        lines.append(head)
    for label, value in (answers or {}).items():
        if secret.search(str(label)) or not str(value or "").strip():
            continue
        lines.append(f"{label}: {value}")
    return "\n".join(lines)


def reconcile_prefilled(planned, observed):
    """Browser-autofill / prefilled values vs Visaly's planned answers.

    What is already in the box wins (it may be the candidate's own paste
    or their browser's autofill): a differing planned answer is NOT
    written over it. Returns (kept, conflicts): kept maps label to the
    observed value with unknown provenance; conflicts names the labels
    where the two disagreed, for the trust check to flag."""
    kept, conflicts = {}, []
    planned = {str(k): str(v) for k, v in (planned or {}).items()}
    for label, value in (observed or {}).items():
        text = str(value or "").strip()
        if not text:
            continue
        kept[str(label)] = text
        want = planned.get(str(label), "").strip()
        if want and " ".join(want.split()).casefold() != \
                " ".join(text.split()).casefold():
            conflicts.append(str(label))
    return kept, conflicts


_CREDENTIAL_OVERLAY = re.compile(
    r"password manager|1password|bitwarden|lastpass|dashlane|keepass|"
    r"autofill.*(password|credential|sign.?in)|saved (password|login|"
    r"credential)|use (saved|stored) (password|login)", re.I)


def overlay_action(text="", *, has_password=False):
    """What Visaly may do with an overlay covering a field. Credential
    surfaces are never interacted with; a plain autofill suggestion list
    is left alone too (the candidate's browser, the candidate's choice)
    and the field is scrolled clear instead. Returns 'never-touch',
    'scroll-clear' or 'dismiss-allowed' (existing overlay rules decide)."""
    if has_password or _CREDENTIAL_OVERLAY.search(str(text or "")):
        return "never-touch"
    if re.search(r"autofill|auto-fill|suggested (address|profile)|"
                 r"saved address", str(text or ""), re.I):
        return "scroll-clear"
    return "dismiss-allowed"
