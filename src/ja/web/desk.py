"""The Application desk: one organised view of the applications in hand.

Three bands, in the order the candidate needs them: what Visaly is working on now, what
waits for the candidate, and what was sent. Every row carries one code from CODES, so the
page, the badges and the counts all say the same thing.
"""

import json
import re
from pathlib import Path

from .. import fillsession, status as status_mod, trustcheck
from . import autopilot, campaign, decline, state

# code -> (label on the chip, tone). Tones: teal = Visaly is working, amber = your turn,
# green = sent, grey = skipped.
CODES = {
    "working": ("Working", "teal"), "queued": ("Next in line", "teal"),
    "answer": ("Answer needed", "amber"), "signin": ("Sign in", "amber"),
    "robot": ("Robot check", "amber"), "submit": ("Check and submit", "amber"),
    "email": ("Send email", "amber"), "confirm": ("Confirm it went", "amber"),
    "sent": ("Sent by Visaly", "green"), "sent_you": ("Sent by you", "green"),
    "skipped": ("Skipped", "grey"),
}
CODE_OF = {"question": "answer", "signin": "signin", "robot": "robot", "email": "email",
           "check": "confirm"}  # every other stop: open the filled form and submit
STEPS = [("read", "Read the ad"), ("write", "Write CV and letter"), ("send", "Fill the form"),
         ("submit", "Submit")]
STEP_OF = {"handover": "send", "prepare": "read", "read_ads": "read", "write": "write", "write_ahead": "write",
           "submit": "send", "picked": "read", "reading": "read", "writing": "write",
           "sending": "send"}
STAMP = re.compile(r"\d{4}-\d\d-\d\dT[\d:.+Z-]+")
PLAIN = [
    (r"LANGUAGE_REQUIREMENT", "Client-facing sales there needs the local language."),
    (r"No document version passed", "The CV could not be made to pass Visaly's own checks."),
    (r"timed out|could not take over", "The writer did not answer in time."),
    (r"no verified|VERIFIED APPLICATION URL", "The posting has no working application link."),
    (r"closed|no longer", "The posting has closed."),
]


INDEX = Path(__file__).parent / "static" / "index.html"
ENTRY = re.compile(r"/assets/(index-[\w-]+\.js)")
_build = {"mtime": None, "name": None}


def build():
    """The name of the web app's current script file. A page that loaded an older one reloads
    itself, so it never shows buttons the server now sends but that page cannot draw."""
    try:
        mtime = INDEX.stat().st_mtime
        if mtime != _build["mtime"]:
            found = ENTRY.search(INDEX.read_text("utf-8"))
            _build.update(mtime=mtime, name=found.group(1) if found else None)
    except OSError:
        return None
    return _build["name"]


def _plain(detail):
    text = str(detail or "")
    for pattern, said in PLAIN:
        if re.search(pattern, text, re.IGNORECASE):
            return said
    return re.sub(r"^[A-Z_]{4,}: ?", "", text.split("\n")[0])[:200] or "Skipped."


def _todo(code, need, tab, company):
    """(headline, one sentence on what to do) in plain words."""
    form = (need or {}).get("form") or {}
    if code == "answer":
        count = len((need or {}).get("questions") or [])
        coded = (need or {}).get("coded") or 0
        if coded and not count:
            return (f"Answer {coded} question{'s' if coded != 1 else ''} on the form itself",
                    "The form does not show Visaly the words of these questions, only codes. "
                    "Press Open the form: Visaly fills in what it can; answer them "
                    "there, check the rest, and press Submit.")
        if coded:
            return (f"Answer {count} question{'s' if count != 1 else ''} the AI could not answer",
                    f"Type your answer and press Save answers. {coded} more "
                    f"question{'s' if coded != 1 else ''} show no words to Visaly: answer "
                    f"{'them' if coded != 1 else 'it'} in the form itself.")
        return (f"Answer {count} question{'s' if count != 1 else ''} the AI could not answer"
                if count else "Answer the employer's questions",
                "Type your answer and press Save answers. Visaly puts it in the form "
                "and keeps it for future forms, unless it is a personal or legal "
                "answer, which stays with this application only.")
    if code == "signin":
        return (f"Sign in on {form.get('name') or 'the employer’s site'}",
                "Open the form and sign in with your own account, whenever suits you: "
                "Visaly then fills it in by itself. Visaly never signs in for you.")
    if code == "robot" and (need or {}).get("own"):
        return ("Check the form and press Submit yourself",
                "This employer's form checks for robots when Submit is pressed and turns "
                "automated sends away, so Visaly does not press it. Press Open the "
                "form: a browser window opens, Visaly fills in what it can and attaches "
                "your CV. Check it, finish anything left, and press Submit there.")
    if code == "robot":
        return ("Press Submit yourself",
                "This employer's robot check turns automatic sends away, so Visaly "
                "does not press Submit. Open the form, check what is filled in and "
                "anything left for you, then press Submit.")
    if code == "email":
        return ("Send the application email",
                "The employer takes applications by email. It opens in Mail with your CV and "
                "letter attached: read it and press Send.")
    if code == "confirm":
        return ("Did it go through?",
                f"Visaly pressed Submit but the page showed no confirmation. Look for a "
                f"confirmation email from {company or 'the employer'}, then tell Visaly.")
    left = (tab or {}).get("missing") or []
    if left:
        return ("Finish the form and press Submit",
                f"{len(left)} "
                f"question{'s' if len(left) != 1 else ''} only you can answer. Open it, answer "
                "there, check the rest, and press Submit.")
    return ("Check the form and press Submit",
            "Visaly could not finish this one itself. Open the form, check what is "
            "filled in and anything left, then press Submit.")


def _answers(app_id):
    """What Visaly worked out for this form, shown beside the filled form it opens."""
    path = state.folder() / "applications" / app_id / "answers.json"
    try:
        record = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return []
    seen = set(record.get("fields") or [])  # the form's fields at the last look
    saved = {label: value for label, value in (record.get("answers") or {}).items()
             if not seen or label in seen}
    sources = record.get("sources") or {}
    return [{"label": re.sub(r"^\*|\*\s*$", "", str(label)).strip(),
             "value": str(value), "source": sources.get(label) or "rules",
             "ai": str(sources.get(label) or "").startswith(("model", "ai"))}
            for label, value in saved.items() if str(value).strip()][:40]


# "own": open the form in Visaly's browser, filled in, for the candidate to finish
ACTIONS = {
    "answer": ["answer", "own"], "signin": ["own"], "robot": ["own"],
    "submit": ["own", "retry"], "email": ["mail"], "confirm": ["sent", "retry", "own"],
}


def _sent(connection):
    """Every application with a recorded submission, newest first."""
    rows = connection.execute(
        "SELECT o.application_id, o.at, o.reference, o.evidence_json, j.job_json, "
        "(SELECT status FROM application_outcomes l WHERE l.application_id = o.application_id "
        " ORDER BY l.id DESC LIMIT 1) AS latest, "
        "(SELECT COUNT(*) FROM application_outcomes l WHERE l.application_id = o.application_id) "
        " AS n FROM application_outcomes o JOIN applications a ON a.id = o.application_id "
        "JOIN jobs j ON j.id = a.job_id WHERE o.status = 'submitted' ORDER BY o.at DESC LIMIT 60"
    ).fetchall()
    out = []
    for row in rows:
        job = json.loads(row["job_json"])
        seen = str(json.loads(row["evidence_json"] or "{}").get("observed", "")).strip()
        marked = bool(STAMP.fullmatch(seen))  # pressed 'I already sent it': no proof on file
        mine = marked or seen.startswith("You submitted")
        out.append({
            "app_id": row["application_id"], "company": job.get("company") or "",
            "title": job.get("title") or "Application", "country": job.get("country"),
            "at": row["at"], "code": "sent_you" if mine else "sent", "status": row["latest"],
            "proof": None if marked else seen[:220],
            "can_take_back": marked and row["n"] == 1 and not row["reference"],
        })
    return out



def _record(app_id):
    try:
        record = json.loads((state.folder() / "applications" / app_id
                             / "answers.json").read_text("utf-8"))
        return record if isinstance(record, dict) else {}
    except (OSError, ValueError):
        return {}


def _documents_with_dates(app_id, documents):
    out = []
    for doc in documents or []:
        row = dict(doc)
        path = state.folder() / "applications" / str(app_id) / str(doc.get("file") or "")
        try:
            from datetime import UTC, datetime
            row["date"] = datetime.fromtimestamp(
                path.stat().st_mtime, UTC).date().isoformat()
        except OSError:
            pass
        out.append(row)
    return out


def trust_for(app_id, company="", title="", documents=(), history=()):
    """The Bit 18 pre-submit trust check for one application, from its
    record + fill session. Information only; never submits."""
    try:
        session = fillsession.get(state.folder(), app_id)
    except Exception:  # noqa: BLE001
        session = None
    return trustcheck.from_record(
        _record(app_id), session, company=company, title=title,
        history=history, app_id=app_id,
        documents=_documents_with_dates(app_id, documents))


def _status(app_id, code, need, tab, answers, queues, trust=None):
    """The one truthful status (Bit 10) for a desk row, from its fill session
    where there is one; the desk's own stop is the fallback reading, worded
    by the same model so the surfaces cannot disagree."""
    try:
        session = fillsession.get(state.folder(), app_id)
    except Exception:  # noqa: BLE001 - no candidate folder yet: fallback reading
        session = None
    questions = (need or {}).get("questions") or []
    if session is None:
        synthetic = {
            "signin": {"state": "waiting-login", "gate_kind": "signin"},
            "robot": {"state": "parked", "parked": [
                {"label": "Robot check", "reason": "a robot check only you can complete"}]},
            "answer": {"state": "parked", "parked": [
                {"label": q, "reason": "only you know this"} for q in questions]},
        }.get(code, {"state": "parked", "reason": (need or {}).get("title") or ""})
        session = synthetic
    parked = None
    if tab and tab.get("missing"):
        reasons = tab.get("reasons") or {}
        parked = [{"label": name, "reason": reasons.get(name) or "only you know this"}
                  for name in tab["missing"]]
    elif questions and code == "answer":
        parked = [{"label": q, "reason": "only you know this"} for q in questions]
    ai = [a["label"] for a in answers if a.get("ai")]
    error = tab.get("note") if tab and tab.get("state") == "failed" else ""
    return status_mod.derive(session, parked=parked, ai=ai, error=error or "",
                             queue=queues.get(app_id), trust=trust)

def view():
    status = campaign.status()
    run = status.get("run")
    queue = autopilot.status()
    items = (run or {}).get("items") or []
    by_app = {i["app_id"]: i for i in items if i.get("app_id")}
    by_vacancy = {i["vacancy_id"]: i for i in items}
    by_job = {i["job_id"]: i for i in items if i.get("job_id")}  # a write names its job, not its vacancy
    needs = {n["application_id"]: n for n in [*queue["retry_next_run"], *queue["needs_you"]]}
    try:
        queues = status_mod.queue_positions(fillsession.waiting(state.folder()))
    except Exception:  # noqa: BLE001
        queues = {}
    with state.db() as connection:
        active = [dict(r) for r in connection.execute(
            "SELECT id, kind, ref, payload_json, status, progress, created_at, started_at "
            "FROM web_tasks WHERE status IN ('running', 'queued') AND kind IN "
            "('prepare', 'write', 'submit', 'read_ads', 'write_ahead', 'handover') "
            "ORDER BY status = 'running' DESC, created_at, rowid")]
        sent = _sent(connection)
        handed = {}  # app -> the last time its filled form was opened for the candidate
        for row in connection.execute(
                "SELECT ref, status, result_json, error, finished_at FROM web_tasks WHERE "
                "kind = 'handover' AND status IN ('done', 'failed') ORDER BY finished_at"):
            handed[row["ref"]] = dict(row)
        try:
            dismissed = {row[0] for row in connection.execute(
                "SELECT id FROM applications WHERE park_reason LIKE 'DISMISSED%'")}
        except Exception:  # noqa: BLE001 - a bare test database
            dismissed = set()
        who = {}
        for task in active:
            payload = json.loads(task["payload_json"] or "{}")
            app_id = task["ref"] if task["kind"] in ("submit", "handover") \
                else payload.get("app_id")
            task["app_id"] = app_id
            if app_id and app_id not in by_app:
                who[app_id] = autopilot._who(connection, app_id)
    sent_ids = {row["app_id"] for row in sent}

    def base(item=None, app_id=None):
        person = who.get(app_id) or needs.get(app_id) or {}
        item = item or {}
        return {"app_id": item.get("app_id") or app_id, "vacancy_id": item.get("vacancy_id"),
                "company": item.get("company") or person.get("company") or "",
                "title": item.get("title") or person.get("title") or "Application",
                "country": item.get("country") or person.get("country"),
                "url": item.get("url") or person.get("url"),
                "documents": item.get("documents") or []}

    now, busy = [], set()
    for task in active:
        item = by_app.get(task["app_id"]) or by_vacancy.get(task["ref"]) or by_job.get(task["ref"])
        running = task["status"] == "running"
        row = {"task_id": task["id"], "code": "working" if running else "queued",
               "step": STEP_OF[task["kind"]], "progress": task["progress"] if running else None,
               "since": task["started_at"] or task["created_at"]}
        if task["kind"] in ("read_ads", "write_ahead"):
            count = len(json.loads(task["payload_json"] or "{}").get("ids") or [])
            row.update(app_id=None, vacancy_id=None, documents=[], url=None, country=None,
                       company=f"Batch {(run or {}).get('batch') or ''}".strip(),
                       title=(f"Reading all {count} job ads in one call"
                              if task["kind"] == "read_ads"
                              else f"Lining up {count} CVs and letters to write together"))
        elif item or task["app_id"]:
            row.update(base(item, task["app_id"]))
        else:
            row.update(app_id=None, vacancy_id=task["ref"], documents=[], url=None,
                       country=None, company="", title="Reading a job ad")
        if row.get("app_id"):
            busy.add(row["app_id"])
        if row.get("vacancy_id"):
            busy.add(row["vacancy_id"])
        if item and item.get("job_id"):
            busy.add(item["job_id"])
        now.append(row)
    live = bool(run) and run.get("status") in ("running", "waiting")
    if live and not now and not items:
        for code in (status.get("run") or {}).get("countries") or []:
            for card in code.get("shortlist") or []:
                now.append({"task_id": None, "code": "queued", "step": "read",
                            "progress": None, "since": run.get("started_at"),
                            "app_id": None, "vacancy_id": card.get("id"),
                            "company": card.get("company") or "",
                            "title": card.get("title") or "Application",
                            "country": code.get("country"), "url": card.get("url"),
                            "documents": []})
    for item in items:  # between two steps of a live run: the next step is about to start
        if live and item["stage"] in STEP_OF \
                and not ({item["vacancy_id"], item["app_id"], item.get("job_id")} & busy) \
                and item["app_id"] not in sent_ids and item["app_id"] not in needs:
            now.append({**base(item), "task_id": None, "code": "queued",
                        "step": STEP_OF[item["stage"]], "progress": None, "since": item.get("at")})

    declined_rows = []
    try:
        with state.db() as connection:
            for row in connection.execute(
                    "SELECT a.id, j.job_json FROM applications a JOIN jobs j "
                    "ON j.id = a.job_id WHERE a.park_reason LIKE ?",
                    (decline.PREFIX + "%",)):
                job = json.loads(row["job_json"] or "{}")
                declined_rows.append({"app_id": row["id"],
                                      "company": job.get("company") or "",
                                      "title": job.get("title") or ""})
    except Exception:  # noqa: BLE001 - history is a warning aid, never a blocker
        declined_rows = []
    yours, seen = [], set()

    def need_row(basis, need, at):
        app_id = basis["app_id"]
        tab = None
        code = CODE_OF.get((need or {}).get("type"), "submit")
        # a robot check that only a person in their own browser passes
        own = code == "robot" and "own" in ((need or {}).get("actions") or [])
        actions = ["own"] if own else list(ACTIONS[code])
        if "own" in actions and app_id in handed:  # what the last opening of the form did
            last = handed[app_id]
            done = json.loads(last["result_json"] or "{}") if last["status"] == "done" else {}
            tab = {"state": "ready" if done else "failed", "filled": done.get("filled", 0),
                   "attached": done.get("attached") or [],
                   "missing": done.get("left") or [], "reasons": done.get("reasons") or {},
                   "home": done.get("home"),
                   "note": "" if done else "The form could not be opened: "
                           + str(last["error"] or "try once more")[:160]}
            if done.get("needs_cv"):
                actions.append("files")  # the form took no file from Visaly: attach it by hand
        if code == "answer" and not (need or {}).get("questions"):
            actions = ["retry", "own"]
        headline, todo = _todo(code, {**(need or {}), "own": own}, tab, basis["company"])
        answers = _answers(app_id) if "own" in actions else []
        history = ([{"app_id": r["app_id"], "company": r["company"],
                     "title": r["title"], "state": "sent", "at": r.get("at")}
                    for r in sent]
                   + [{"app_id": r.get("app_id"), "company": r.get("company"),
                       "title": r.get("title"), "state": "dismissed"}
                      for r in declined_rows])
        trust = trust_for(app_id, basis["company"], basis["title"],
                          basis.get("documents") or [], history)
        status = _status(app_id, code, need, tab, answers, queues, trust=trust)
        return {**basis, "code": code, "headline": headline, "todo": todo, "actions": actions,
                "status": status, "trust": trust,
                "questions": (need or {}).get("questions") or [],
                "email": (need or {}).get("email"), "form": (need or {}).get("form"),
                "tab": tab and {k: tab.get(k) for k in ("state", "filled", "attached", "missing", "reasons", "note", "home")},
                "answers": answers,
                "at": (need or {}).get("at") or at}

    for item in reversed(items):
        app_id = item.get("app_id")
        written = any(d["file"].endswith(".pdf") for d in item.get("documents") or [])
        waiting = item["stage"] == "needs_you" or (item["stage"] == "skipped" and written) \
            or (app_id in needs and item["stage"] != "sent")
        if not app_id or not waiting or app_id in busy or app_id in sent_ids \
                or app_id in dismissed:
            continue
        seen.add(app_id)
        yours.append(need_row(base(item), needs.get(app_id), item.get("at")))
    earlier = []
    for need in queue["needs_you"]:  # from earlier runs
        app_id = need["application_id"]
        if app_id in seen or app_id in busy or app_id in sent_ids \
                or app_id in dismissed or need["type"] == "prep":
            continue
        seen.add(app_id)
        earlier.append(need_row(base(None, app_id), need, need.get("at")))
    yours += earlier
    later = [{"app_id": n["application_id"], "company": n.get("company") or ""}
             for n in queue["retry_next_run"]
             if n["application_id"] not in seen | busy | sent_ids]

    skipped = [{**base(item), "code": "skipped", "reason": _plain(item.get("detail"))}
               for item in reversed(items)
               if item["stage"] == "skipped" and item.get("app_id") not in seen | busy | sent_ids
               and (item.get("app_id") or item["vacancy_id"]) not in busy]
    return {
        "build": build(),
        "codes": {code: {"label": label, "tone": tone} for code, (label, tone) in CODES.items()},
        "declines": decline.reasons(),  # why the candidate may decline a waiting job
        "steps": [{"id": key, "label": label} for key, label in STEPS],
        "run": run and {"batch": run.get("batch"), "status": run["status"],
                        "started_at": run.get("started_at"), "sent": run.get("sent", 0)},
        "now": now, "needs_you": yours, "later": later, "sent": sent, "skipped": skipped,
        "log": ((run or {}).get("log") or [])[:40],
        "counts": {"working": len(now), "needs_you": len(yours), "sent": len(sent),
                   "skipped": len(skipped)},
    }
