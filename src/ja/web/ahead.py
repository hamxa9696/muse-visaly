"""Answering an application form's questions before the form is opened (Bit 5).

Some hiring platforms publish every question of a job's form, with its choices: Greenhouse
(`?questions=true` on the job board API) and Recruitee (the offer's open questions). For
every other form, the questions almost every application asks are prepared instead: work
authorisation, sponsorship, notice, salary, relocation, links, and the two written
answers (why this company, why you fit). Once the CV and letter are written, Visaly
answers them as the form would ask them (the answer bank, the candidate's standing
answers and rules, then the AI once for what is left), and keeps the answers with the
application, stamped with a fingerprint of the profile, job and documents they were
prepared from. When the candidate opens the form, quick fields fill from them at once
instead of waiting for the AI; a variant wording of a prepared question reuses its
answer (screening's earlier-answer paraphrase match), and answers prepared from a
profile, CV or job that has since changed are dropped, never filled stale.

python -m ja.web.ahead APP-ID   (prints one JSON line: how many were answered ahead)
"""

import hashlib
import json
import re
import sys
from urllib.parse import parse_qs, urlsplit

from .. import netguard, screening, tracking
from ..applylinks import resolve
from . import state

TIMEOUT = 10
# the platforms' kinds of question, as the form's own controls are called in fill.js
GREENHOUSE_TYPES = {"input_text": "text", "textarea": "textarea", "multi_value_single_select": "select",
                    "multi_value_multi_select": "checkbox", "input_hidden": None, "input_file": None}
SKIP = re.compile(r"^(first|last|full|preferred)? ?name$|^e-?mail|^phone|^resume|^cv\b|^cover letter$",
                  re.IGNORECASE)  # filled from the profile and the documents, never asked


def _get_json(url):
    _final, body = netguard.fetch_bytes(
        url, limit=2_000_000, timeout=TIMEOUT,
        headers={"Accept": "application/json", "User-Agent": "Visaly"})
    return json.loads(body.decode("utf-8"))


def greenhouse_ids(url, board=None):
    """(board, job id) of a Greenhouse form or posting link, else None. Most employers link
    to the job on their own site (`?gh_jid=<id>`): then the board Visaly found it on
    (`greenhouse:<board>`) names it."""
    parts = urlsplit(url or "")
    host = (parts.hostname or "").lower()
    query = parse_qs(parts.query)
    slug = re.compile(r"[\w-]{1,80}\Z")
    if (board or "").startswith("greenhouse:") and (query.get("gh_jid") or [""])[0].isdigit() \
            and slug.match(board.split(":", 1)[1]):
        return board.split(":", 1)[1], query["gh_jid"][0]
    if host == "greenhouse.io" or host.endswith(".greenhouse.io"):
        if query.get("for") and query.get("token") and slug.match(query["for"][0]) \
                and query["token"][0].isdigit():  # the embedded form
            return query["for"][0], query["token"][0]
        found = re.match(r"^/([\w-]+)/jobs/(\d+)", parts.path)
        if found:
            return found.group(1), found.group(2)
    return None


def recruitee_ids(url):
    """(company, offer slug) of a Recruitee posting, else None."""
    parts = urlsplit(url or "")
    host = (parts.hostname or "").lower()
    found = re.match(r"^/o/([\w-]+)", parts.path)
    if re.fullmatch(r"[\w-]+\.recruitee\.com", host) and found:
        return host.split(".")[0], found.group(1)
    return None


def questions(url, get=_get_json, board=None):
    """The form's own questions for a posting, as fill.js would see them: label, type,
    required, options. Empty when the platform does not publish them."""
    found = []
    ids = greenhouse_ids(url, board)
    if ids:
        data = get(f"https://boards-api.greenhouse.io/v1/boards/{ids[0]}/jobs/{ids[1]}?questions=true")
        for item in data.get("questions") or []:
            label = " ".join(str(item.get("label") or "").split())
            fields = [f for f in item.get("fields") or [] if GREENHOUSE_TYPES.get(f.get("type"))]
            if not label or not fields or SKIP.search(label):
                continue
            field = fields[0]
            found.append({"label": label[:300], "type": GREENHOUSE_TYPES[field["type"]],
                          "required": bool(item.get("required")),
                          "options": [str(v.get("label"))[:200] for v in field.get("values") or []][:60]})
        return found
    ids = recruitee_ids(url)
    if ids:
        offer = get(f"https://{ids[0]}.recruitee.com/api/offers/{ids[1]}").get("offer") or {}
        for item in offer.get("open_questions") or []:
            label = " ".join(str(item.get("body") or item.get("title") or "").split())
            if not label or SKIP.search(label):
                continue
            options = [str(o.get("body") or o.get("title") or "")[:200]
                       for o in item.get("open_question_options") or []]
            kind = str(item.get("kind") or "")
            found.append({"label": label[:300], "required": bool(item.get("required")),
                          "type": "select" if options and "single" in kind else
                          "checkbox" if options else "textarea" if "text" in kind and "string" not in kind else "text",
                          "options": [o for o in options if o][:60]})
    return found


# The questions almost every application form asks, in their commonest words.
# Prepared for forms whose questions are not published, so opening one does
# not wait on the AI for answers that were knowable while the candidate was
# still browsing. Marked required so the AI is asked once, ahead, for the
# written answers; a likely question the AI cannot answer is NOT remembered
# as unknown (the real form may ask it in words it can answer).
LIKELY = [
    {"label": "Are you legally authorised to work in this country?", "type": "select",
     "required": True, "options": ["Yes", "No"]},
    {"label": "Will you now or in the future require visa sponsorship?", "type": "select",
     "required": True, "options": ["Yes", "No"]},
    {"label": "What is your notice period?", "type": "text", "required": True, "options": []},
    {"label": "When can you start?", "type": "text", "required": True, "options": []},
    {"label": "What are your salary expectations?", "type": "text", "required": True,
     "options": []},
    {"label": "Are you willing to relocate for this role?", "type": "select",
     "required": True, "options": ["Yes", "No"]},
    {"label": "LinkedIn Profile", "type": "text", "required": True, "options": []},
    {"label": "Portfolio or website", "type": "text", "required": True, "options": []},
    {"label": "Why do you want to work for this company?", "type": "textarea",
     "required": True, "options": []},
    {"label": "Why are you a good fit for this role?", "type": "textarea",
     "required": True, "options": []},
]


def fingerprint(folder, app_id):
    """What the prepared answers were prepared from: the application's profile
    revision and job, and its written documents. Any change to profile, CV,
    letter or job changes this, and prepared answers are then dropped rather
    than filled stale. Empty when it cannot be read (nothing is dropped on a
    guess)."""
    try:
        with state.db() as connection:
            row = connection.execute(
                "SELECT a.profile_digest, j.job_json FROM applications a "
                "JOIN jobs j ON j.id = a.job_id WHERE a.id = ?", (app_id,)).fetchone()
        if not row:
            return ""
        mark = hashlib.sha256()
        mark.update(str(row[0] or "").encode("utf-8"))
        mark.update(str(row[1] or "").encode("utf-8"))
        for name in ("doc-model.json", "cv.pdf", "letter.pdf"):
            path = folder / "applications" / app_id / name
            if path.is_file():
                mark.update(path.read_bytes())
        return mark.hexdigest()[:24]
    except Exception:  # noqa: BLE001 - no fingerprint: prepared answers stand
        return ""


def fresh(saved, folder, app_id):
    """The saved record with stale prepared answers removed: if the profile,
    CV, letter or job changed since they were prepared, they go (the form
    asks again, with the new facts). The candidate's own bank answers are
    untouched: own_first puts them over anything prepared."""
    prepared = (saved or {}).get("prepared") or {}
    labels = prepared.get("labels") or []
    if not labels or not prepared.get("fingerprint"):
        return saved
    now = fingerprint(folder, app_id)
    if not now or now == prepared["fingerprint"]:
        return saved
    out = dict(saved)
    out["answers"] = {label: value for label, value in (saved.get("answers") or {}).items()
                      if label not in labels}
    out["sources"] = {label: value for label, value in (saved.get("sources") or {}).items()
                      if label not in labels}
    out.pop("prepared", None)
    return out


def answer_ahead(app_id, *, host=None, get=_get_json):
    """Answer an application's published form questions now and keep the answers."""
    from . import extract, handoff  # noqa: PLC0415 - the reading tools load late

    folder = state.folder()
    with state.db() as connection:
        package = tracking.ready_package(connection, folder, app_id)
    url = resolve(package.get("apply_url"), package.get("company")) or package.get("apply_url")
    board = None
    with state.db() as connection:  # the board the job was found on: names a Greenhouse job
        found = connection.execute(  # linked on the employer's own site
            "SELECT j.external_id FROM applications a JOIN jobs j ON j.id = a.job_id"
            " WHERE a.id = ?", (app_id,)).fetchone()
        if found and found[0]:
            row = connection.execute("SELECT board FROM vacancies WHERE id = ?",
                                     (str(found[0]).rsplit("-", 1)[0],)).fetchone()
            board = row[0] if row else None
    try:
        asked = questions(url, get=get, board=board)
    except (OSError, ValueError, KeyError, TypeError):
        asked = []
    published = bool(asked)
    if not asked:  # not published: prepare the questions every form asks
        asked = [dict(q) for q in LIKELY]
    try:
        saved = json.loads((folder / "applications" / app_id / "answers.json").read_text("utf-8"))
    except (OSError, ValueError):
        saved = {}
    saved = fresh(saved, folder, app_id)  # stale prepared answers are re-prepared
    known = {screening.input_key(label) for label in (saved.get("answers") or {})}
    asked = [q for q in asked if screening.input_key(q["label"]) not in known]
    if not asked:
        return {"app": app_id, "asked": 0, "answered": 0, "published": published}
    answer = screening.resolver_for(folder, app_id, host=host if host is not None else extract.cloud_host())
    values = answer(asked) or {}
    report = dict(getattr(answer, "report", None) or {})
    if not published:
        # a likely question left unanswered ahead is asked again on the real
        # form, in its real words: never remembered as unknown
        report["unknown"] = []
    prepared = {"fingerprint": fingerprint(folder, app_id), "at": state.now(),
                "published": published,
                "labels": sorted({*((saved.get("prepared") or {}).get("labels") or []),
                                  *values})}
    handoff.keep_answers(folder, app_id, asked, values, report,
                         ahead=state.now(), prepared=prepared)
    return {"app": app_id, "asked": len(asked), "answered": len(values),
            "published": published}


def main():
    result = answer_ahead(sys.argv[1])
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
