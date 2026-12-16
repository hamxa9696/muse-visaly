"""File names an employer and the candidate can read: who, what, which employer, which job.

The stored files keep their fixed names (cv.pdf, letter.pdf) because their checksums are
verified before every send. This gives the name they are uploaded, attached and downloaded
under, e.g. "Jane Doe - CV - Cohere - Customer Success Manager.pdf".
"""

import functools
import json
import re
import shutil
from pathlib import Path

from .db import transaction

KINDS = {"cv": "CV", "letter": "Cover Letter"}
UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


def clean(value, limit):
    text = " ".join(UNSAFE.sub(" ", str(value or "")).split()).strip(" .-")
    if len(text) > limit:  # cut at a word, and never leave a bracket open
        text = text[:limit].rsplit(" ", 1)[0]
    if text.count("(") > text.count(")"):
        text = text[:text.rindex("(")]
    return text.rstrip(" .-,(&")


def build(person, kind, company, title, suffix):
    parts = [clean(person, 40), KINDS.get(kind, kind), clean(company, 40), clean(title, 60)]
    return " - ".join(part for part in parts if part) + suffix


@functools.lru_cache(maxsize=512)
def _facts(folder, app_id):
    with transaction(Path(folder)) as connection:
        row = connection.execute(
            "SELECT j.job_json, p.profile_json FROM applications a JOIN jobs j ON j.id = a.job_id "
            "LEFT JOIN profile_revisions p ON p.digest = a.profile_digest WHERE a.id = ?",
            (app_id,)).fetchone()
    if not row:
        return None
    job = json.loads(row["job_json"])
    person = json.loads(row["profile_json"]).get("name") if row["profile_json"] else ""
    return person, job.get("company"), job.get("title")


def display_name(path):
    """The readable name for a stored application document; its own name when unknown."""
    path = Path(path)
    kind = path.stem
    if kind not in KINDS or path.parent.parent.name != "applications":
        return path.name
    try:
        facts = _facts(str(path.parents[2]), path.parent.name)
    except Exception:  # noqa: BLE001 - a name is never worth failing a send for
        facts = None
    if not facts:
        return path.name
    return build(facts[0], kind, facts[1], facts[2], path.suffix)


def upload(path):
    """What to hand a file input: the stored bytes under the readable name."""
    path = Path(path)
    mime = {"pdf": "application/pdf",
            "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
    return {"name": display_name(path), "buffer": path.read_bytes(),
            "mimeType": mime.get(path.suffix.lstrip("."), "application/octet-stream")}


def named_copy(path):
    """A copy under the readable name (for email attachments, which need a real file)."""
    path = Path(path)
    target = path.parent / "named" / display_name(path)
    target.parent.mkdir(mode=0o700, exist_ok=True)
    if not target.is_file() or target.stat().st_mtime < path.stat().st_mtime:
        shutil.copyfile(path, target)
        target.chmod(0o600)
    return target


def trading_name(company):
    """The name a company is known by, not its registered entity: "3261813 NS Ltd. o/a Harvey's
    2561" -> "Harvey's". The part after o/a, t/a, d/b/a or "trading as", without a leading
    registration number or a trailing branch number."""
    name = " ".join(str(company or "").split())
    parts = re.split(r"\s+(?:o/a|t/a|d/b/a|dba|trading as|operating as)\s+", name, flags=re.IGNORECASE)
    if len(parts) > 1 and parts[-1].strip():
        name = re.sub(r"\s+#?\d{2,}$", "", parts[-1])  # a branch or store number at the end
    name = re.sub(r"^\d{5,}\s+", "", name)            # a registration number in front
    return name.strip(" ,.-") or str(company or "")

