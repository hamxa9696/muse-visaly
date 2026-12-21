"""Visaly's local API and web app server. Start with `ja web` (or `python -m ja.web.app`).

Listens on 127.0.0.1 only and refuses requests whose Host or Origin is not this machine, so a
web page elsewhere can't drive it (DNS-rebinding and cross-site protection).
"""

import glob
import hashlib
import json
import logging
import os
from collections import Counter
from datetime import UTC, datetime, timedelta
import re
import sys
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .. import (desktop, discovery, keystore, library, naming, policy, run, sponsors,
                structure, tracking)
from ..writer import crystalbank
from . import (assistant, autopilot, campaign, daily, decline, desk, errors, firstrun, formanswers, fresh, handoff, inbox, places, sources, state,
               tasks, vault)

log = logging.getLogger(__name__)

PORT = int(os.environ.get("VISALY_PORT") or 8765)  # another port only for a second copy (tests)
handoff.PORT = PORT
STATIC = Path(__file__).parent / "static"
LOCAL_HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}", "127.0.0.1:5173", "localhost:5173"}


@asynccontextmanager
async def lifespan(_app):
    stop = tasks.start()

    def warm():  # the first load of the lists is slow; do it before the candidate asks
        try:
            firstrun.writer_details()  # the local writer's state: kept five minutes
            stats()
            campaign.batches()  # reads every ad once to see which jobs fit the CV
        except Exception as error:  # noqa: BLE001 - no candidate yet
            log.warning("warm-up skipped: %s", error)

    threading.Thread(target=warm, name="visaly-warm", daemon=True).start()

    def tidy():  # the readable Documents folder follows every new CV, letter and reply
        while not stop.wait(5):
            try:
                library.refresh(state.folder(), every=60)
            except ValueError:  # no candidate yet
                pass

    threading.Thread(target=tidy, name="visaly-library", daemon=True).start()
    yield
    stop.set()


app = FastAPI(title="Visaly", lifespan=lifespan, docs_url=None, redoc_url=None)

# --- shared error contract ---------------------------------------------------------------
# Every error response, from every path (handlers, validation, the
# middleware, unexpected crashes), is the shared shape from
# ja.web.errors: {"code": <machine name>, "userMessage": "<plain
# words>", "detail": "<plain words>"}. The detail is ALWAYS a plain
# string the dashboard can show as-is (backward compatible with
# older bundles): never FastAPI's default validation list, never a
# dict, never empty, and an unexpected crash never leaks its
# message, type or paths.
PLAIN_ERROR = errors.PLAIN_ERROR
PLAIN_BAD_REQUEST = errors.PLAIN_BAD_REQUEST


def _plain_detail(detail, fallback=PLAIN_BAD_REQUEST):
    """Coerce any error detail to one plain string (see contract above)."""
    return errors.plain_detail(detail, fallback)


def _error_response(status, detail, fallback=PLAIN_BAD_REQUEST,
                    headers=None, code=None, user_message=None, **extra):
    body = errors.error_body(
        code, user_message if user_message is not None
        else _plain_detail(detail, fallback),
        detail=_plain_detail(detail, fallback), status=status, **extra)
    return JSONResponse(body, status_code=status,
                        headers={**SECURITY_HEADERS, **(headers or {})})


@app.exception_handler(errors.ApiError)
def api_error(_request, error):
    return _error_response(error.status, error.detail, code=error.code,
                           user_message=error.user_message)


@app.exception_handler(tasks.SetupNeeded)
def setup_needed(_request, error):
    """Applying before set-up is finished: say what is still needed (searching never asks)."""
    return _error_response(409, str(error), code="setup_needed",
                           setup_needed=True)


@app.exception_handler(RequestValidationError)
def validation_error(_request, error):
    """A request Visaly could not read (wrong shape, bad JSON, ...).

    FastAPI's default detail is a list echoing the input back; the
    dashboard toast can only show plain words, so name the fields to
    check and nothing the person sent."""
    fields = []
    for item in error.errors():
        loc = [part for part in item.get("loc", ())
               if isinstance(part, str)
               and part not in ("body", "query", "path", "header", "cookie")]
        if loc and loc[-1] not in fields:
            fields.append(loc[-1])
    if fields:
        detail = ("Check " + ", ".join(f"“{name}”" for name in fields[:3])
                  + " and try again.")
    else:
        detail = PLAIN_BAD_REQUEST
    return _error_response(422, detail, code="invalid_request")


@app.exception_handler(StarletteHTTPException)
def http_error(_request, error):
    detail = error.detail
    if error.status_code == 404 and detail in (None, "Not Found"):
        detail = "Not found."
    elif error.status_code == 405 and detail in (None, "Method Not Allowed"):
        detail = "That way of asking is not used here. Reload Visaly and try again."
    return _error_response(
        error.status_code, detail,
        code=getattr(error, "error_code", None),
        user_message=getattr(error, "user_message", None),
        headers=getattr(error, "headers", None))


@app.exception_handler(Exception)
def unexpected_error(_request, _error):
    """An unexpected crash: plain words only. The real error stays in
    the server log (Starlette re-raises after this response); its
    message, type and file paths never reach the dashboard."""
    return _error_response(500, PLAIN_ERROR, fallback=PLAIN_ERROR,
                           code="unexpected_error")


MAX_BODY = 32_000_000  # a 20 MB document, base64-encoded, with headroom (Bit 27)
FILLER_PATHS = ("/api/filler/done", "/api/filler/hello", "/api/filler/sent",
                "/api/filler/typed", "/api/filler/seen", "/api/filler/trace",
                "/api/filler/survival",
                "/api/filler/pending", "/api/filler/panel")
FILLER_PREFIXES = ("/api/filler/answer/", "/api/filler/open/", "/api/filler/decline/",
                   "/api/filler/guide/", "/api/filler/choose/", "/api/filler/operate/",
                   "/api/filler/operated/", "/api/filler/pending/", "/api/filler/session/")
# Direct file links the candidate clicks (no header possible): read-only, and a
# cross-site page still cannot read the response (no CORS is ever granted).
FILE_GETS = ("/api/files/", "/api/letterfile/", "/api/library/file", "/api/documents/file")
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; "
                               "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
                               "font-src 'self' data:; connect-src 'self'; worker-src 'self'; "
                               "frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Resource-Policy": "same-origin",
}


def _filler_request(request):
    path = request.url.path
    return (path in FILLER_PATHS or path.startswith(FILLER_PREFIXES)) \
        and handoff.known(request.headers.get("x-visaly"))


def _extension_pairing_request(request):
    """The pairing probe/hello from the candidate's own Chrome extension.

    An extension fetch carries Origin: chrome-extension://<id> and
    Sec-Fetch-Site: cross-site, which the cross-site guard below refused —
    so the probe read "Cross-site request refused" instead of Visaly's
    front page, pairing concluded Visaly was not Visaly, and a wrong code
    got a misleading 403 instead of the route's plain refusal. These three
    reads are safe to let through the guard (the Host check above still
    applies, and no CORS is granted, so a web page still cannot read the
    answer): the front page is public static files, the identity answer
    carries no code or candidate detail, and hello itself is gated by the
    pairing code in its handler."""
    path = request.url.path
    # Bit 51: the identity read itself is public proof (app name +
    # build, no code, no candidate detail; Host check still applies
    # and no CORS is granted, so a web page cannot read it). The
    # launcher/installer probe carries no extension Origin and no
    # dashboard header — refusing it made a current server look
    # stale and the restart proof could never pass.
    if request.method == "GET" and path == "/api/filler/identity":
        return True
    origin = request.headers.get("origin") or ""
    if not origin.startswith("chrome-extension://"):
        return False
    return (request.method == "GET" and path == "/") \
        or (request.method == "POST" and path == "/api/filler/hello")


@app.middleware("http")
async def local_only(request: Request, call_next):
    if request.headers.get("host") not in LOCAL_HOSTS:
        return _error_response(403, "Visaly only answers on this computer.")
    try:
        length = int(request.headers.get("content-length") or 0)
    except ValueError:
        length = MAX_BODY + 1
    if length < 0 or length > MAX_BODY:
        return _error_response(413, "That request is too large.")
    path = request.url.path
    filler = _filler_request(request) or _extension_pairing_request(request)
    origin = request.headers.get("origin")
    if origin and origin.split("//", 1)[-1] not in LOCAL_HOSTS and not filler:
        return _error_response(403, "Cross-site request refused.")
    if request.headers.get("sec-fetch-site") == "cross-site" and not filler:
        return _error_response(403, "Cross-site request refused.")
    # CSRF defence (Bit 27): every dashboard API call carries a custom header a
    # cross-site page cannot set without a CORS preflight we never grant. This
    # also covers requests with no Origin at all, which the old check let by.
    if path.startswith("/api/") and not filler \
            and not (request.method == "GET" and path.startswith(FILE_GETS)) \
            and request.headers.get("x-visaly-app") != "1":
        return _error_response(403, "Cross-site request refused.")
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        # The declared length is not the cap: a chunked body (or a lying
        # header) is counted as it streams, and refused past the cap
        # before any handler sees it. The counted body is replayed.
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > MAX_BODY:
                return _error_response(413, "That request is too large.")
        counted = bytes(body)

        async def replay():
            return {"type": "http.request", "body": counted, "more_body": False}

        request._receive = replay  # noqa: SLF001 - Starlette's body channel
        # Starlette's _CachedRequest replays only a body cached via
        # body(); a body consumed via stream() is handed downstream as
        # EMPTY, so every handler saw {} — the explicit_open flag (and
        # every other POST value) never arrived, whatever the bundle
        # sent. Cache the counted body where wrapped_receive looks.
        request._body = counted  # noqa: SLF001 - Starlette's body cache
    try:
        response = await call_next(request)
    except ValueError as error:
        # ValueError is this codebase's plain-words domain error; an
        # empty one still owes the dashboard a readable string.
        return _error_response(400, str(error))
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    return response


def fail(message, code=400, error_code=None, user_message=None):
    # Coerced through the shared contract: a list/dict/None message
    # from some helper still reaches the dashboard as plain words.
    # The exception's detail stays that plain string (older readers);
    # error_code/user_message ride along for the shared shape.
    shaped = HTTPException(code, _plain_detail(message))
    shaped.error_code = errors.clean_code(error_code, code)
    shaped.user_message = _plain_detail(
        user_message if user_message is not None else message)
    raise shaped


def _explicit_click(body, flag, message):
    """Guard for the three explicit-click extension endpoints.

    A current bundle sends {flag: true}; an older (stale) bundle
    already open in the person's Chrome sends {} — that click is
    still theirs, and the middleware has already required the
    dashboard's own CSRF header, which a cross-site page cannot set,
    so a missing flag is accepted instead of surfacing the guard
    toast. A flag sent as anything but true, or any truly unknown
    key, is still refused: no request value reaches a command/path."""
    if not isinstance(body, dict) or set(body) - {flag} \
            or (flag in body and body[flag] is not True):
        fail(message)


# --- overview ------------------------------------------------------------------------------


@app.get("/api/overview")
def overview(brief: bool = False):
    try:
        name = state.candidate()
    except ValueError:
        return {"ready": False}
    if brief:  # Today needs only who it is for; the numbers come from /api/stats
        return {"ready": True, "candidate": name}
    marks = fresh.settings(state.folder())
    since = marks["jobs_since"] or ""
    with state.db() as connection:
        report = tracking.report(connection)
        open_jobs = connection.execute(
            "SELECT COUNT(*) FROM vacancies WHERE missed_runs < 2 AND last_seen >= ?",
            (since,)).fetchone()[0]
        new_jobs = connection.execute(
            "SELECT COUNT(*) FROM vacancies WHERE missed_runs < 2 AND first_seen >= "
            "strftime('%Y-%m-%dT%H:%M:%S', 'now', '-1 day') AND last_seen >= ?",
            (since,)).fetchone()[0]
        saved = connection.execute(
            "SELECT COUNT(*) FROM saved_jobs WHERE state='saved'").fetchone()[0]
    needs = [a for a in report["applications"] if a["status"] in ("parked", "uncertain")]  # not
    # 'dismissed': the candidate set those aside
    to_write = [a for a in report["applications"] if a["status"] == "qualified"]
    return {
        "ready": True,
        "candidate": name,
        "counts": report["counts"],
        "open_jobs": open_jobs,
        "new_jobs": new_jobs,
        "saved_jobs": saved,
        "needs_you": needs[:12],
        "to_write": to_write[:12],
        "tasks": tasks.listing(8, since=marks["activity_since"]),
        "destinations": jobs(family=True, limit=1)["groups"],
        "board_check": _board_check(),
        "journey": _journey(report["applications"]),
        "memory_free": tasks.free_percent(),
        "auto_submit": policy.auto_submit_enabled(state.folder()),
    }


SENT = {"submitted", "uncertain", "acknowledged", "assessment", "interview", "offer", "rejected"}


def _by_country(applications, where):
    """Sent applications per country, with the employers' answers, most sent first."""
    from .places import COUNTRY_NAMES  # noqa: PLC0415

    rows = {}
    for app in applications:
        if app["status"] not in SENT - {"uncertain"}:
            continue
        code = (where.get(app["application_id"]) or "").upper() or "??"
        row = rows.setdefault(code, {"country": code, "name": COUNTRY_NAMES.get(code, code),
                                     "sent": 0, "replied": 0, "interview": 0})
        row["sent"] += 1
        row["replied"] += app["status"] in ("offer", "interview", "assessment", "rejected")
        row["interview"] += app["status"] in ("offer", "interview", "assessment")
    return sorted(rows.values(), key=lambda r: -r["sent"])
REPLIED = ("offer", "interview", "assessment", "acknowledged", "rejected")


@app.get("/api/stats")
def stats():
    """The numbers on Today: jobs found, applications sent, replies, and the last two weeks."""
    marks = fresh.settings(state.folder())
    # days are the candidate's own: times are kept in UTC, "today" is by this computer's clock
    today = datetime.now().astimezone().date()
    midnight = datetime.combine(today, datetime.min.time()).astimezone().astimezone(UTC)
    with state.db() as connection:
        report = tracking.report(connection)
        sent_at = [str(run.local_day(row["at"])) for row in connection.execute(
            "SELECT MIN(at) AS at FROM application_outcomes WHERE status='submitted' "
            "GROUP BY application_id") if row["at"]]
        calls = connection.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(est_in + est_out), 0) AS tokens FROM agent_calls "
            "WHERE at >= ?", (int(midnight.timestamp()),)).fetchone()
        # where the sent applications went, and which countries answered
        where = {row["id"]: row["country"] for row in connection.execute(
            "SELECT a.id, json_extract(j.job_json, '$.country') AS country FROM applications a "
            "JOIN jobs j ON j.id = a.job_id")}
    queue = autopilot.status()
    found = jobs(family=True, blue=bool(marks.get("any_role", True)), limit=1)
    routed = lambda g: g["programme"] + g["register"] + g["ad"]  # noqa: E731
    count = lambda states: sum(a["status"] in states for a in report["applications"])  # noqa: E731
    # a reply is the employer's answer; an automatic "we received your application" is not one
    sent, replied = count(SENT - {"uncertain"}), count(set(REPLIED) - {"acknowledged"})
    days = [(today - timedelta(days=back)).isoformat() for back in range(13, -1, -1)]
    return {
        "jobs": {"relevant": found["total"], "with_route": sum(routed(g) for g in found["groups"]),
                 "new_today": sum(g["new"] for g in found["groups"]),
                 "countries": [{"country": g["country"], "name": g["name"], "total": g["total"],
                                "new": g["new"], "with_route": routed(g)}
                               for g in found["groups"] if g["country"]]},
        "applications": {"sent": sent, "sent_today": sent_at.count(today.isoformat()),
                         "sent_week": sum(d >= (today - timedelta(days=6)).isoformat() for d in sent_at),
                         "queue": len(queue["up_next"]) + len(queue["to_write"]),
                         "working": len(queue["sending"]) + len(queue["writing"]),
                         "needs_you": len(queue["needs_you"])},
        "replies": {"total": replied, "interview": count({"interview", "assessment"}),
                    "offer": count({"offer"}), "rejected": count({"rejected"}),
                    "acknowledged": count({"acknowledged"}),
                    "rate": round(100 * replied / sent) if sent else None},
        "days": [{"day": d, "sent": sent_at.count(d)} for d in days],
        "written": count(SENT | {"docs_ready", "parked"}),
        "by_country": _by_country(report["applications"], where),
        "model": {"calls_today": calls["n"], "tokens_today": calls["tokens"]},
        "search": daily.settings(),
    }


@app.get("/api/replies")
def replies():
    """Applications employers have answered, newest first within each kind of answer, and the
    ones still waiting."""
    with state.db() as connection:
        report = tracking.report(connection)
        history = {}
        for row in connection.execute(
                "SELECT application_id, status, at, evidence_json FROM application_outcomes "
                "ORDER BY id"):
            proof = state.loads(row["evidence_json"], {})
            note = proof.get("observation") or proof.get("subject") or proof.get("summary") \
                if isinstance(proof, dict) else None
            history.setdefault(row["application_id"], []).append(
                {"status": row["status"], "at": row["at"], "note": (note or "")[:300] or None})
        country = {row["id"]: json.loads(row["job_json"]).get("country") for row in
                   connection.execute("SELECT a.id, j.job_json FROM applications a "
                                      "JOIN jobs j ON j.id = a.job_id")}
    groups = {status: [] for status in REPLIED}
    waiting = []
    for item in report["applications"]:
        entry = {**item, "country": country.get(item["application_id"]),
                 "timeline": history.get(item["application_id"], [])}
        if item["status"] in groups:
            groups[item["status"]].append(entry)
        elif item["status"] == "submitted":
            waiting.append(entry)
    for found in (*groups.values(), waiting):
        found.sort(key=lambda a: a["updated_at"] or "", reverse=True)
    return {"groups": groups, "waiting": waiting, "mailbox": inbox.status(),
            "unclear": inbox.unclear()}


@app.post("/api/replies/paste")
def replies_paste(body: dict = Body(...)):
    """An employer's email the candidate pasted: matched to its application and recorded when
    its meaning is clear (or when the candidate says what it means)."""
    from .. import mail  # noqa: PLC0415

    try:
        return mail.check_text(state.folder(), body.get("text"), body.get("application_id"),
                               status=body.get("status"))
    except ValueError as error:
        fail(str(error))


@app.post("/api/replies/check")
def replies_check():
    """Read the inbox now and record what employers answered."""
    return {"result": inbox.check(), "mailbox": inbox.status()}


def _journey(applications):
    """How far applications have got (for the Today banner's scene) and the latest thing an
    employer-facing application did."""
    count = lambda states: sum(a["status"] in states for a in applications)  # noqa: E731
    sent = [a for a in applications if a["status"] in SENT and a.get("updated_at")]
    latest = max(sent, key=lambda a: a["updated_at"], default=None)
    return {
        "ready": count({"docs_ready"}), "applied": count(SENT),
        "replied": count({"acknowledged", "assessment", "interview", "offer", "rejected"}),
        "interview": count({"assessment", "interview", "offer"}), "offer": count({"offer"}),
        "rejected": count({"rejected"}),
        "latest": latest and {k: latest.get(k) for k in ("status", "updated_at", "title", "company")},
    }


def _board_check():
    """Live progress of the Canadian employer careers-board check (shown on Today)."""
    from .. import boards

    try:
        return boards.progress("CA")
    except Exception:  # noqa: BLE001 - a missing register file only hides the line
        return None


# --- jobs ----------------------------------------------------------------------------------


def _forms():
    """Employers whose application form asked about sponsorship (evidence kept by screening)."""
    try:
        return sponsors.forms()
    except Exception:  # noqa: BLE001 - a missing register file only hides this evidence
        return {}


_PARSED, _CARDS = {}, {}  # each job's parsed record and card, until the job itself changes


def _fingerprint(text):
    return hashlib.sha256((text or "").encode("utf-8", "replace")).hexdigest()


def _parsed(row):
    """A vacancy record, or None when the stored JSON is corrupt: one bad
    row hides one job, never the whole list."""
    key = (row["id"], _fingerprint(row["vacancy_json"]))
    if key not in _PARSED:
        if len(_PARSED) > 30_000:
            _PARSED.clear()
        try:
            value = json.loads(row["vacancy_json"])
        except (TypeError, ValueError):
            value = None
        _PARSED[key] = value if isinstance(value, dict) else None
    return _PARSED[key]


def _vacancy_card(row, data, saved, postings=1, mine=(), forms=None):
    """A job's card, worked out once until the job, its saved state, its employer's count of
    openings or the candidate's categories change (the Jobs page asks every 15 s: building
    2,500 cards each time took seconds while a search was running beside it)."""
    record = _fingerprint(row["vacancy_json"]) if "vacancy_json" in row.keys() \
        else _fingerprint(json.dumps(data, sort_keys=True, default=str))
    evidence = _fingerprint(json.dumps(
        {str(k): v for k, v in (forms or {}).items()}, sort_keys=True, default=str)) \
        if forms else ""
    key = (row["id"], record, row["first_seen"],
           row["last_seen"] if "last_seen" in row.keys() else None,
           saved.get(row["id"]), postings, tuple(sorted(mine)), evidence)
    if key not in _CARDS:
        if len(_CARDS) > 30_000:
            _CARDS.clear()
        _CARDS[key] = _build_card(row, data, saved, postings, mine, forms)
    return dict(_CARDS[key])


def _build_card(row, data, saved, postings=1, mine=(), forms=None):
    data = data if isinstance(data, dict) else {}
    title = data.get("title") if isinstance(data.get("title"), str) else ""
    company = data.get("company") if isinstance(data.get("company"), str) else ""
    sponsorship = data.get("sponsorship")
    sponsorship = sponsorship if isinstance(sponsorship, dict) else {}
    try:
        tier = discovery.tier_of(sponsorship)
    except (KeyError, TypeError, AttributeError):
        tier = None
    loc = data.get("structured_location")
    loc = loc if isinstance(loc, dict) else {}
    city = loc.get("city") if isinstance(loc.get("city"), str) else None
    loc_country = loc.get("country") if isinstance(loc.get("country"), str) else None
    location = data.get("location") if isinstance(data.get("location"), str) \
        else ", ".join(filter(None, [city, loc_country]))
    country = places.country_of(loc_country, location, row["board"])
    route, route_kind = places.route_of(sponsorship, country)
    form = None
    if route_kind == "none" and forms:  # the third kind of evidence: the form asks
        form = sponsors.form_evidence(company, country, forms)
        if form:
            route, route_kind = places.FORM_ROUTE, "form"
    board_size = data.get("board_size")
    postings = max(postings, board_size if isinstance(board_size, int)
                   and not isinstance(board_size, bool) and board_size > 0 else 0)
    jobbank = data.get("jobbank")
    jobbank = jobbank if isinstance(jobbank, dict) else {}
    description = data.get("description")
    card = {
        "id": row["id"], "title": title, "company": company,
        "location": location, "country": country,
        "country_name": places.COUNTRY_NAMES.get(country, country or "Country not stated"),
        "remote": data.get("remote") is True,
        "tier": tier, "tier_label": route, "route_kind": route_kind,
        "category": places.category_of(title),
        "collar": places.collar_of(title),
        "sponsorship": sponsorship.get("category"),
        "source": data.get("source"), "board": row["board"],
        "family": places.family_of(title),
        "first_seen": row["first_seen"], "saved": saved.get(row["id"]),
        "last_seen": row["last_seen"] if "last_seen" in row.keys() else None,
        "posted_at": data.get("posted_at"),
        "closes_at": data.get("closes_at") or jobbank.get("until"),
        "url": data.get("apply_url"),
        "restriction": places.restriction(
            row["id"], title, description if isinstance(description, str) else ""),
        "size": places.size_of(postings),
        "evidence": form or sponsorship.get("evidence"),
    }
    card["chance"] = places.chance(card, postings, mine)
    return card


@app.get("/api/jobs")
def jobs(q: str = "", tier: int = 0, remote: bool = False, family: bool = False,
         view: str = "all", country: str = "", category: str = "", limit: int = 50,
         offset: int = 0, blue: bool = False, collar: str = "", every: bool = False):
    """Jobs since the fresh start, grouped by country in the candidate's order, best visa route
    first within each country. `family` keeps the candidate's categories; `category` picks one."""
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    tier = max(0, min(tier, 9))
    q = (q or "")[:200]
    marks = fresh.settings(state.folder())
    order, wanted = marks["countries"], set(marks["categories"])
    with state.read() as connection:
        saved = {r["vacancy_id"]: r["state"] for r in connection.execute(
            "SELECT vacancy_id, state FROM saved_jobs")}
        rows = connection.execute(
            "SELECT id, board, vacancy_json, first_seen, last_seen FROM vacancies WHERE missed_runs < 2 "
            "AND (last_seen >= ? OR id IN (SELECT vacancy_id FROM saved_jobs WHERE state='saved'))",
            (marks["jobs_since"] or "",)).fetchall()
    words = [w for w in q.lower().split() if w]
    cards, everywhere = [], []
    loaded = [(row, data) for row in rows if (data := _parsed(row)) is not None]
    firm = lambda data: (data.get("company") if isinstance(data.get("company"), str)
                         else "").casefold().strip()  # noqa: E731
    postings = Counter(firm(data) for _, data in loaded)  # open jobs per employer
    forms = _forms()
    for row, data in loaded:
        if saved.get(row["id"]) == "hidden" and view != "hidden":
            continue
        if view == "saved" and saved.get(row["id"]) != "saved":
            continue
        if view == "hidden" and saved.get(row["id"]) != "hidden":
            continue
        sponsorship = data.get("sponsorship")
        if isinstance(sponsorship, dict) and sponsorship.get("category") == "D":
            continue
        if words:
            text = lambda key: data.get(key) if isinstance(data.get(key), str) else ""  # noqa: E731
            hay = f"{text('title')} {text('company')} {text('location')}".lower()
            if not all(w in hay or w in text("description")[:4000].lower() for w in words):
                continue
        card = _vacancy_card(row, data, saved, postings[firm(data)], wanted, forms)
        if family and card["restriction"]:  # citizens only, or a security clearance
            continue
        if tier and card["tier"] > tier:
            continue
        if remote and not card["remote"]:
            continue
        if family and card["category"] not in wanted and not (blue and card["collar"] == "blue"):
            continue
        if collar and card["collar"] != collar:
            continue
        if family and places.aimed_elsewhere(card["title"], card["country"]):
            continue
        if category and card["category"] != category:
            continue
        if card["country"] not in order:  # only the candidate's destination countries
            continue
        everywhere.append(card)
        if country and (card["country"] or "").upper() != country.upper():
            continue
        cards.append(card)
    rank = lambda c: places.country_rank(c["country"], order)  # noqa: E731
    cards.sort(key=lambda c: c["first_seen"], reverse=True)  # newest first within a tier
    cards.sort(key=lambda c: (rank(c), c["tier"] or 9))
    by_country = {code: {"country": code, "name": places.COUNTRY_NAMES.get(code, code),
                         "total": 0, "new": 0, "programme": 0, "register": 0, "ad": 0}
                  for code in order}
    day_ago = (datetime.now(UTC) - timedelta(days=1)).isoformat(timespec="seconds")
    for card in everywhere:
        group = by_country.setdefault(card["country"], {
            "country": card["country"], "name": card["country_name"], "total": 0, "new": 0,
            "programme": 0, "register": 0, "ad": 0})
        group["total"] += 1
        group["new"] += (card["first_seen"] or "") >= day_ago
        if card["route_kind"] in group:
            group[card["route_kind"]] += 1
    groups = sorted(by_country.values(), key=lambda g: places.country_rank(g["country"], order))
    return {"total": len(cards),
            "jobs": cards[:5000] if every else cards[offset: offset + limit],
            "countries": [g["country"] for g in groups if g["country"]], "groups": groups,
            "categories": places.CATEGORIES, "since": marks["jobs_since"]}


@app.get("/api/jobs/{vacancy_id}")
def job(vacancy_id: str):
    with state.db() as connection:
        row, data = discovery.vacancy(connection, vacancy_id)
        saved = {r["vacancy_id"]: r["state"] for r in connection.execute(
            "SELECT vacancy_id, state FROM saved_jobs WHERE vacancy_id=?", (vacancy_id,))}
        external = f"{vacancy_id}-{row['content_hash'][:12]}"
        prepared = connection.execute(
            "SELECT j.id AS job_id, a.id AS app_id, a.state FROM jobs j LEFT JOIN applications a "
            "ON a.job_id=j.id WHERE j.external_id=?", (external,)).fetchone()
    data = data if isinstance(data, dict) else {}
    return {**_vacancy_card(row, data, saved),
            "description": data.get("description") if isinstance(
                data.get("description"), str) else "",
            "sponsorship_detail": data.get("sponsorship") if isinstance(
                data.get("sponsorship"), dict) else {},
            "prepared": dict(prepared) if prepared else None}


@app.post("/api/jobs/{vacancy_id}/mark")
def mark(vacancy_id: str, body: dict = Body(...)):
    choice = body.get("state")
    with state.db() as connection:
        if choice in ("saved", "hidden"):
            connection.execute(
                "INSERT INTO saved_jobs(vacancy_id, state, at) VALUES (?, ?, ?) ON CONFLICT"
                "(vacancy_id) DO UPDATE SET state=excluded.state, at=excluded.at",
                (vacancy_id, choice, state.now()))
        else:
            connection.execute("DELETE FROM saved_jobs WHERE vacancy_id=?", (vacancy_id,))
    return {"ok": True}


@app.post("/api/jobs/{vacancy_id}/prepare")
def prepare(vacancy_id: str):
    return {"task": tasks.add("prepare", vacancy_id)}


@app.post("/api/dashboard/fresh")
def dashboard_fresh(body: dict = Body(default={})):
    """Fresh start (reversible): see fresh.start."""
    return fresh.start(state.folder(), countries=body.get("countries"),
                       categories=body.get("categories"))


@app.post("/api/start-over")
def start_over():
    """Set every unsent application aside and put the last run away (reversible)."""
    if (campaign.load() or {}).get("status") == "running":
        fail("Stop the run first.")
    return fresh.clear_queue(state.folder())


@app.get("/api/sources")
def source_list():
    have_adzuna = bool(sources.keychain("visaly-adzuna", "app_id"))
    return [{"id": k, **v, "ready": (not v["key"]) or have_adzuna}
            for k, v in sources.SOURCES.items() if k != "boards"]


@app.post("/api/search")
def search(body: dict = Body(...)):
    query = str(body.get("query", "")).strip()[:120]
    chosen = [s for s in body.get("sources") or ["arbeitnow", "jobtech", "adzuna"]
              if s in sources.SOURCES]
    return {"task": tasks.add("search", query or None, {"query": query, "sources": chosen})}


@app.get("/api/find-jobs")
def find_jobs_state():
    """The daily job search: whether it is on, when it last ran and when it runs next."""
    with state.db() as connection:
        live = connection.execute(
            "SELECT kind, progress, status FROM web_tasks WHERE kind IN ('daily', 'search', "
            "'jobbank', 'careers', 'workable', 'eures', 'boards', 's1jobs') AND status IN "
            "('queued', 'running') "
            "ORDER BY created_at"
        ).fetchall()
        last = connection.execute(
            "SELECT result_json, finished_at FROM web_tasks WHERE kind='daily' AND "
            "status='done' ORDER BY finished_at DESC LIMIT 1").fetchone()
    return {**daily.settings(), "running": [dict(r) for r in live],
            "wait_until": daily.wait_until(),
            "last_result": state.loads(last["result_json"], {}) if last else None,
            "last_finished": last["finished_at"] if last else None}


@app.post("/api/find-jobs")
def find_jobs(body: dict = Body(default={})):
    """Search now, or switch the 24-hour search on or off."""
    if "on" in body:
        daily.save(on=bool(body["on"]))
    if body.get("now"):
        later = daily.wait_until()
        if later:  # once every 24 hours, whether pressed or scheduled
            fail("Jobs were searched less than 24 hours ago; "
                 f"the next search can start at {later}.", 409)
        tasks.find_jobs()
    return find_jobs_state()


@app.post("/api/careers")
def careers(body: dict = Body(...)):
    url = discovery.safe_url(str(body.get("url", "")))
    company = str(body.get("company") or "").strip()[:120]
    return {"task": tasks.add("careers", url, {"company": company} if company else None)}


@app.post("/api/sources/{name}")
def run_source(name: str, body: dict = Body(default={})):
    """Widen the pool without a model: `workable` reads Workable's job site country by
    country; `boards` checks employers on the official lists for a hosted job board and reads
    the boards found; `s1jobs` reads Scotland's own job site. All keep only titles the
    candidate could do."""
    if name not in ("workable", "boards", "s1jobs"):
        raise HTTPException(404, "Unknown source.")
    countries = [str(c).upper()[:2] for c in body.get("countries") or []]
    payload = {"countries": countries or None, "limit": int(body.get("limit") or 40)}
    places = [str(p).strip()[:60] for p in body.get("places") or [] if str(p).strip()][:20]
    if places:  # employers in these places first (a city, or a region such as Scotland)
        payload["places"] = places
    return {"task": tasks.add(name, ",".join(countries) or "all", payload)}


# --- applications --------------------------------------------------------------------------


def _letters(job_id):
    root = state.folder() / "writer" / "out"
    found = []
    runs = glob.glob(str(root / f"{glob.escape(job_id)}-*"))
    for path in sorted(runs, key=lambda p: Path(p).stat().st_mtime, reverse=True):  # newest
        report = Path(path) / "report.json"
        if report.is_file():
            data = state.loads(report.read_text("utf-8"), {})
            assembled = [d for d in data.get("drafts", []) if d.get("attempt") == "assembled"]
            found.append({"folder": Path(path).name, "provider": data.get("provider"),
                          "model": data.get("model"), "seconds": data.get("seconds"),
                          "passed": bool(assembled) and not assembled[0].get("problems"),
                          "has_pdf": (Path(path) / "letter.pdf").is_file()})
    return found


@app.get("/api/applications")
def applications():
    with state.db() as connection:
        report = tracking.report(connection)
        rows = {r["id"]: r for r in connection.execute(
            "SELECT a.id, a.job_id, a.park_reason, j.job_json FROM applications a "
            "JOIN jobs j ON j.id=a.job_id")}
    queue = autopilot.status()
    where = {}  # application id -> (section, plain line), most specific last
    for n in queue["retry_next_run"]:
        where[n["application_id"]] = ("queue", "Will be tried again on the next run.")
    for n in queue["up_next"]:
        where[n["application_id"]] = ("queue", "Documents ready: waiting its turn to be sent.")
    for n in queue["to_write"]:
        where[n["application_id"]] = ("queue", "Waiting for its CV and cover letter to be written.")
    for n in queue["needs_you"]:
        where[n["application_id"]] = ("you", n["title"] + "." if n["title"] else None)
    for n in queue["sending"]:
        where[n["application_id"]] = ("now", "Being sent right now.")
    items = []
    for item in report["applications"]:
        row = rows.get(item["application_id"])
        job_data = json.loads(row["job_json"]) if row else {}
        status = item["status"]
        if status in ("submitted", "acknowledged", "assessment", "interview", "offer"):
            section, line = "sent", None
        elif status in ("rejected", "withdrawn", "dismissed") or (
                row and (row["park_reason"] or "").startswith("DISMISSED")):
            section, line = "closed", None
        else:
            section, line = where.get(item["application_id"], (
                "you" if status in ("parked", "uncertain") else "queue",
                autopilot.plain_reason(row["park_reason"]) if row and row["park_reason"] else None))
        items.append({**item, "job_id": row["job_id"] if row else None,
                      "park_reason": row["park_reason"] if row else None,
                      "country": job_data.get("country"), "url": job_data.get("apply_url"),
                      "section": section, "line": line})
    return {"counts": report["counts"], "applications": items}


@app.get("/api/applications/{app_id}")
def application(app_id: str):
    with state.db() as connection:
        row, job_data = tracking.application(connection, app_id)
        row = connection.execute("SELECT * FROM applications WHERE id=?", (app_id,)).fetchone()
        outcomes = [dict(r) for r in connection.execute(
            "SELECT status, at, reference FROM application_outcomes WHERE application_id=? "
            "ORDER BY id", (app_id,))]
    docs = state.folder() / "applications" / app_id
    files = sorted(p.name for p in docs.glob("*") if p.is_file()) if docs.is_dir() else []
    return {"id": app_id, "state": row["state"], "park_reason": row["park_reason"],
            "job_id": row["job_id"], "job": job_data, "outcomes": outcomes, "files": files,
            "letters": _letters(row["job_id"])}


@app.get("/api/applications/{app_id}/sent")
def application_sent(app_id: str):
    """Exactly what went (or would go) to the employer: the answers, the CV and letter text,
    how and when it was sent, and the candidate's verdicts on each part."""
    from ..writer import feedback as fb  # noqa: PLC0415

    folder = state.folder()
    docs = folder / "applications" / app_id
    if not docs.is_dir() or "/" in app_id or ".." in app_id:
        fail("Unknown application.", 404,
             error_code="unknown_application")
    saved = state.loads((docs / "answers.json").read_text("utf-8"), {}) if (
        docs / "answers.json").is_file() else {}
    given = saved.get("answers") or {}
    answers = [{"question": q, "answer": given[q]} for q in (saved.get("fields") or given)
               if q in given]
    model = state.loads((docs / "doc-model.json").read_text("utf-8"), {}) if (
        docs / "doc-model.json").is_file() else {}

    def text_of(kind):
        return [{"type": b.get("type"), "text": b.get("text")}
                for b in (model.get(kind) or {}).get("blocks", []) if b.get("text")]

    with state.db() as connection:
        attempt = connection.execute(
            "SELECT state, updated_at, observation FROM submission_attempts WHERE "
            "application_id = ?", (app_id,)).fetchone()
        events = [dict(r) for r in connection.execute(
            "SELECT at, kind, substr(detail, 1, 400) AS detail FROM run_events WHERE ref = ? "
            "AND kind LIKE 'submit%' ORDER BY id DESC LIMIT 8", (app_id,))]
    email = state.loads((docs / "email.json").read_text("utf-8"), None) if (
        docs / "email.json").is_file() else None
    for event in events:
        event["plain"] = autopilot.plain_reason(event["detail"]) if event["detail"] else None
    return {
        "answers": answers, "answered_at": saved.get("at"),
        "cv": text_of("cv"), "letter": text_of("letter"),
        "attempt": dict(attempt) if attempt else None, "events": events,
        "email": {k: email.get(k) for k in ("to", "subject", "body")} if email else None,
        "pictures": [n for n in ("after-submit.png", "portal.png", "screenshot.png")
                     if (docs / n).is_file()],
        "feedback": fb.latest(folder, app_id),
    }


@app.post("/api/applications/{app_id}/feedback")
def application_feedback(app_id: str, body: dict = Body(...)):
    """The candidate's verdict on one part: good/bad with a note; for a form answer, a correct
    answer is kept for every later form asking the same question."""
    from ..writer import feedback as fb  # noqa: PLC0415
    from ..writer import lessons  # noqa: PLC0415

    part = body.get("part")
    if part not in fb.PARTS:
        fail("Unknown part.")
    verdict = body.get("verdict")
    if verdict not in ("good", "bad", None):
        fail("Verdict is good or bad.")
    with state.db() as connection:
        row, job_data = tracking.application(connection, app_id)
    record = {"app_id": app_id, "job_id": row["job_id"], "company": job_data.get("company"),
              "title": job_data.get("title"), "part": part, "verdict": verdict,
              "note": str(body.get("note") or "")[:1000]}
    if body.get("rating") is not None:
        record["rating"] = max(1, min(5, int(body["rating"])))
        if part == "overall":
            lessons.annotate(state.folder(), row["job_id"], rating=record["rating"])
    if part == "answers":
        record["question"] = str(body.get("question") or "")[:400]
        correction = str(body.get("correction") or "").strip()
        if correction:
            record["correction"] = correction[:2000]
            formanswers.save_bank_answer(record["question"], correction)
    fb.save(state.folder(), record)
    return {"ok": True, "feedback": fb.latest(state.folder(), app_id)}


@app.get("/api/documents")
def documents_list():
    return vault.documents()


@app.post("/api/documents")
def documents_upload(body: dict = Body(...)):
    try:
        added = vault.upload(body.get("name"), str(body.get("data") or ""), body.get("folder"))
        library.refresh(state.folder(), every=0)
        return {**added, **vault.documents()}
    except ValueError as error:
        fail(str(error))


@app.post("/api/documents/kind")
def documents_kind(body: dict = Body(...)):
    """Candidate corrects the auto-sorting, or picks the main CV (Bit 62)."""
    try:
        result = vault.set_kind(body.get("name"), body.get("kind"),
                                primary=bool(body.get("primary")))
        library.refresh(state.folder(), every=0)
        return result
    except ValueError as error:
        fail(str(error))


@app.get("/api/strategy")
def strategy_get():
    from ..writer import strategy  # noqa: PLC0415

    return strategy.load(state.folder())


@app.post("/api/fill/{name}")
def fill(name: str, body: dict = Body(default={})):
    """Read details from the CV, estimate salaries, or answer common form questions (one AI call,
    queued like every other): autofill.py."""
    from . import autofill  # noqa: PLC0415

    if name not in autofill.TASKS:
        fail("Unknown.", 404)
    if name != "salary":
        return autofill.start(name, {})
    # Countries/roles in whatever shape the page sent (a list, "GB, IE",
    # full names, UK/UAE): normalised here, never letter-by-letter (Bit 59).
    countries = autofill.normalize_countries(body.get("countries"))
    if not countries:  # fall back to the goals, and say so now if neither
        try:
            countries = autofill.normalize_countries(
                firstrun._answers(state.folder()).get("target_countries"))
        except Exception:  # noqa: BLE001 - no candidate folder yet
            countries = []
    if not countries:
        fail("Pick the countries you want to work in first (Goals), then "
             "estimate from market pay.",
             error_code="salary_countries_missing")
    payload = {"countries": countries}
    roles = body.get("roles") or body.get("role_families")
    if autofill.normalize_roles(roles):
        payload["roles"] = roles
    return autofill.start(name, payload)


@app.get("/api/fill")
def fill_state():
    from . import autofill  # noqa: PLC0415

    folder = state.folder()
    return {"jobs": autofill.job_state(), "details": autofill.details(folder), "salary": autofill.salary(folder)}


@app.get("/api/review")
def review_view():
    """The latest critical reviews of the CVs and letters, and the rules in use."""
    from ..writer import review  # noqa: PLC0415

    folder = state.folder()
    saved = review.load(folder)
    with state.db() as connection:
        last = connection.execute("SELECT status, error, progress FROM web_tasks WHERE kind='review' "
                                  "ORDER BY created_at DESC LIMIT 1").fetchone()
    total = tasks.sent_total()
    since = total - int(((saved.get("reviews") or [{}])[-1]).get("sent_total") or 0)
    return {"reviews": saved.get("reviews", [])[-6:], "rules": saved.get("rules", []),
            "off": saved.get("off", []), "sent_total": total, "since_last": since,
            "every_days": review.EVERY_DAYS, "new_sent": review.NEW_SENT,
            "task": dict(last) if last else None}


@app.post("/api/review")
def review_now():
    return {"task": tasks.add("review", None, {"sent_total": tasks.sent_total()})}


@app.post("/api/review/rule")
def review_rule(body: dict = Body(...)):
    """Switch one of the review's rules off (or on again): the candidate has the last word."""
    from ..writer import review  # noqa: PLC0415

    folder = state.folder()
    saved = review.load(folder)
    rule, on = str(body.get("rule") or ""), bool(body.get("on"))
    if rule not in (saved.get("rules") or []):
        fail("Unknown rule.", 404)
    off = set(saved.get("off") or [])
    off = off - {rule} if on else off | {rule}
    saved["off"] = sorted(off)
    path = folder / "writer" / review.FILE
    path.write_text(json.dumps(saved, ensure_ascii=False, indent=1), "utf-8")
    return review_view()


@app.post("/api/strategy/build")
def strategy_build():
    from ..writer import strategy  # noqa: PLC0415

    if not strategy.load(state.folder())["can_build"]:
        fail("Confirm what Visaly knows about you first (Documents page), then build the strategy.")
    return {"task": tasks.add("strategy")}



# --- file routes: one contained, non-link file, served with a safe type ---
_FILE_TYPES = {
    ".pdf": "application/pdf",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".doc": "application/msword",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
}
_FILE_INLINE = (".pdf", ".txt", ".md", ".png", ".jpg", ".jpeg")


def _safe_file(root, *parts):
    """root/parts as a real file, or None: every part one plain segment
    (no separators from either system, no ..), no symlink component on
    the way, and the resolved file inside the resolved root. Anything
    else — html/svg/js included — is never served inline same-origin."""
    root = Path(root)
    if root.is_symlink():
        return None
    current = root
    for part in parts:
        if not isinstance(part, str) or not part or part in (".", "..") \
                or "/" in part or "\\" in part or "\x00" in part:
            return None
        current = current / part
        if current.is_symlink():
            return None
    if not current.is_file():
        return None
    if not current.resolve().is_relative_to(root.resolve()):
        return None
    return current


def _serve_file(path, download=False, filename=None):
    suffix = path.suffix.lower()
    inline = not download and suffix in _FILE_INLINE
    return FileResponse(
        path, media_type=_FILE_TYPES.get(suffix, "application/octet-stream"),
        filename=filename or path.name,
        content_disposition_type="inline" if inline else "attachment")


@app.get("/api/library")
def library_list(path: str = ""):
    """One folder of the candidate's Documents folder (their documents and every application's
    files, sorted), for the folder view in the app."""
    try:
        return library.listing(state.folder(), path)
    except ValueError as error:
        fail(str(error), 404)


@app.get("/api/library/file")
def library_file(path: str, download: bool = False):
    try:
        found = library.file_path(state.folder(), path)
    except ValueError as error:
        fail(str(error), 404)
    root = state.folder() / library.ROOT
    try:
        parts = found.relative_to(root).parts
    except ValueError:
        fail("Not found.", 404)
    if _safe_file(root, *parts) is None:
        fail("Not found.", 404)
    return _serve_file(found, download)


@app.get("/api/documents/file")
def documents_file(name: str, download: bool = False):
    """One of the candidate's own documents (the original file, or the text read from it)."""
    name = str(name or "").replace("\\", "/").rsplit("/", 1)[-1]
    base = state.folder() / "onboarding"
    found = _safe_file(base / "sources", name) or _safe_file(base, f"{name}.txt")
    if not found:
        fail("No such document.", 404)
    return _serve_file(found, download)


@app.post("/api/documents/reveal")
def documents_reveal():
    """Open the candidate's Documents folder (their documents and every application's files,
    sorted) in Finder or File Explorer."""
    root = library.build(state.folder())
    desktop.reveal(root / "About this folder.txt")
    return {"shown": True, "path": str(root)}


@app.post("/api/documents/remove")
def documents_remove(body: dict = Body(...)):
    try:
        return vault.remove(body.get("name"))
    except ValueError as error:
        fail(str(error))


@app.get("/api/knowledge")
def knowledge():
    return vault.knowledge()


@app.post("/api/knowledge/rebuild")
def knowledge_rebuild():
    return {"task": tasks.add("kb", "knowledge-base")}


@app.post("/api/knowledge/confirm")
def knowledge_confirm():
    return vault.confirm()


@app.post("/api/knowledge/edit")
def knowledge_edit(body: dict = Body(...)):
    try:
        return vault.edit(str(body.get("section") or ""), str(body.get("key") or ""),
                          body.get("change") or {}, bool(body.get("delete")))
    except ValueError as error:
        fail(str(error))


@app.post("/api/knowledge/add")
def knowledge_add(body: dict = Body(...)):
    try:
        return vault.add_fact(body.get("type"), body.get("text"))
    except ValueError as error:
        fail(str(error))


@app.post("/api/knowledge/gap")
def knowledge_gap(body: dict = Body(...)):
    try:
        return vault.answer_gap(body.get("question"), body.get("answer"))
    except ValueError as error:
        fail(str(error))


@app.post("/api/applications/{app_id}/write")
def write(app_id: str, body: dict = Body(default={})):
    with state.db() as connection:
        row = connection.execute("SELECT job_id FROM applications WHERE id=?",
                                 (app_id,)).fetchone()
    if not row:
        fail("Unknown application.", 404,
             error_code="unknown_application")
    return {"task": tasks.add("write", row["job_id"], {"preview": bool(body.get("preview")),
                                                       "app_id": app_id})}


@app.get("/api/filler/pending")
def filler_pending(request: Request, home: str = "window", build: str = ""):
    """For Visaly's own form helper: the postings it should fill (addresses only)."""
    found = handoff.pending(home, request.headers.get("x-visaly"), build)
    if found is None:
        fail("Unknown.", 404)
    return found


@app.get("/api/filler/pending/{app_id}")
def filler_answers(request: Request, app_id: str, owner: str = "", url: str = ""):
    """For the helper: the answers for a form it found. The claiming
    page's address is checked server-side against the form's own."""
    data = handoff.answers(app_id, request.headers.get("x-visaly"),
                           owner=owner or None, url=url or None)
    if data is None:
        fail("Nothing to fill in.", 404)
    return data


@app.get("/api/filler/session/{app_id}")
def filler_session(request: Request, app_id: str, owner: str = ""):
    """For the helper watching a gated page: still waiting, and for how long."""
    found = handoff.session(app_id, request.headers.get("x-visaly"), owner=owner or None)
    if found is None:
        fail("Unknown.", 404)
    return found


@app.post("/api/filler/done")
def filler_done(request: Request, body: dict = Body(...)):
    if not handoff.done(str(body.get("app")), body.get("result"), request.headers.get("x-visaly")):
        fail("Unknown.", 404)
    return {"ok": True}


@app.post("/api/filler/answer/{app_id}")
def filler_answer(app_id: str, request: Request, body: dict = Body(...)):
    """From the helper: questions on the live form that the saved answers do not cover."""
    found = handoff.more(app_id, body.get("fields"), request.headers.get("x-visaly"),
                         job=str(body.get("_job") or "")[:64] or None,
                         best=body.get("best") is True)
    if found is None:
        fail("Unknown.", 404)
    return found


@app.post("/api/filler/guide/{app_id}")
def filler_guide(app_id: str, request: Request, body: dict = Body(...)):
    """From the helper: no known button opens the form; the AI picks the one that does."""
    found = handoff.guide(app_id, body, request.headers.get("x-visaly"),
                          job=str(body.get("_job") or "")[:64] or None)
    if found is None:
        fail("Unknown.", 404)
    return found


@app.post("/api/filler/choose/{app_id}")
def filler_choose(app_id: str, request: Request, body: dict = Body(...)):
    """From the helper: answers that are none of a list's choices as written; the AI matches."""
    found = handoff.choose(app_id, body.get("fields"), request.headers.get("x-visaly"),
                           job=str(body.get("_job") or "")[:64] or None)
    if found is None:
        fail("Unknown.", 404)
    return found


@app.post("/api/filler/operate/{app_id}")
def filler_operate(app_id: str, request: Request, body: dict = Body(...)):
    """From the helper: a required box it cannot read; the AI plans steps in a fixed language."""
    found = handoff.operate(app_id, body, request.headers.get("x-visaly"),
                            job=str(body.get("_job") or "")[:64] or None)
    if found is None:
        fail("Unknown.", 404)
    return found


@app.post("/api/filler/operated/{app_id}")
def filler_operated(app_id: str, request: Request, body: dict = Body(...)):
    """From the helper: whether a recipe or the AI's plan set the box (kept as a recipe)."""
    found = handoff.operated(app_id, body, request.headers.get("x-visaly"))
    if found is None:
        fail("Unknown.", 404)
    return found


@app.get("/api/filler/panel")
def filler_panel(request: Request):
    """The Visaly panel beside the form in Visaly's browser."""
    found = handoff.panel(request.headers.get("x-visaly"))
    if found is None:
        fail("Not found.", 404)
    return found


@app.post("/api/filler/open/{app_id}")
def filler_open(app_id: str, request: Request):
    """From the Visaly panel: open another waiting form, filled in."""
    if not handoff.known(request.headers.get("x-visaly")) or not handoff.APP_ID.fullmatch(app_id):
        fail("Not found.", 404)
    return handoff_fill(app_id)


@app.post("/api/filler/survival")
def filler_survival(request: Request, body: dict = Body(...)):
    """From the survival watcher: a later step filled in the page (Bit 62)."""
    if not handoff.survival(str(body.get("app")), body.get("result"),
                            request.headers.get("x-visaly")):
        fail("Unknown.", 404)
    return {"ok": True}


@app.post("/api/filler/typed")
def filler_typed(request: Request, body: dict = Body(...)):
    """From the helper: what the candidate typed in a handed-over form (kept once sent)."""
    if not handoff.typed(body.get("app"), body.get("typed"), request.headers.get("x-visaly"),
                         body.get("kinds")):
        fail("Unknown.", 404)
    return {"ok": True}


@app.post("/api/filler/trace")
def filler_trace(request: Request, body: dict = Body(...)):
    """From the helper: how far it got on a page, for finding where a form stops."""
    if not handoff.trace(body, request.headers.get("x-visaly")):
        fail("Unknown.", 404)
    return {"ok": True}


@app.post("/api/filler/seen")
def filler_seen(request: Request, body: dict = Body(...)):
    """From the helper: the questions one step of a form asked (Visaly's record of forms)."""
    if not handoff.seen(body.get("app"), body.get("url"), body.get("fields"),
                        request.headers.get("x-visaly"), steps=body.get("steps")):
        fail("Unknown.", 404)
    return {"ok": True}


@app.get("/api/forms/knowledge")
def forms_knowledge():
    """What Visaly knows about forms: questions and their types, sites, visits, and what failed
    and how it was solved. Also rewrites forms-knowledge.md in the candidate's folder."""
    from .. import knowledge  # noqa: PLC0415

    folder = state.folder()
    path = knowledge.write_report(folder)
    return {**knowledge.view(folder), "report": str(path)}


@app.post("/api/filler/sent")
def filler_sent(request: Request, body: dict = Body(...)):
    """From the helper: the employer's page confirmed a form the candidate submitted."""
    if not handoff.sent(body.get("app"), body.get("receipt"), body.get("url"),
                        request.headers.get("x-visaly"), body.get("typed")):
        fail("Unknown.", 404)
    return {"ok": True}


@app.get("/api/filler/identity")
def filler_identity():
    """Pairing probe: who is answering, and which extension build this app
    expects. No code is needed and none is revealed, so the extension can
    check it is talking to a current Visaly before sending the code."""
    return handoff.identity()


@app.post("/api/filler/hello")
def filler_hello(request: Request, home: str = "window", build: str = "",
                 body: dict = Body(default={})):
    if not handoff.hello(home, request.headers.get("x-visaly"), build,
                         permission=(body or {}).get("permission")):
        fail("Unknown.", 404)
    # Handshake back: the extension compares extension_build with its own
    # stamp and names a stale staged folder instead of failing vaguely.
    return {"ok": True, **handoff.identity()}


@app.post("/api/handoff/{app_id}/fill")
def handoff_fill(app_id: str):
    """Open the application form in Visaly's browser, already filled in, for the
    candidate to check and submit. Shows under 'Working on now' while it fills."""
    with state.db() as connection:
        try:
            tracking.ready_package(connection, state.folder(), app_id)
        except ValueError as error:
            fail(str(error), 404)
    return {"application_id": app_id, "task": tasks.add("handover", app_id)}


@app.post("/api/applications/{app_id}/reveal")
def reveal_files(app_id: str):
    """Show the CV and cover letter in Finder under their readable names, ready to drag in."""
    if not handoff.APP_ID.fullmatch(app_id):
        fail("Unknown application.", 404,
             error_code="unknown_application")
    folder = state.folder() / "applications" / app_id
    shown = None
    for name in ("letter.pdf", "cv.pdf"):
        if (folder / name).is_file():
            shown = naming.named_copy(folder / name)
    if not shown:
        fail("No CV has been written for this application yet.", 404)
    desktop.reveal(shown)
    return {"shown": True}


@app.get("/api/desk")
def desk_view():
    return desk.view()


@app.post("/api/applications/{app_id}/not-sent")
def not_sent(app_id: str):
    """'I marked it sent, but it did not go through': back to the desk, ready to send again."""
    with state.db() as connection:
        try:
            result = tracking.take_back_self_report(connection, app_id)
        except ValueError as error:
            fail(str(error))
        if result["removed"]:
            run.event(connection, "submit_blocked", app_id,
                      "NOT_SENT: you said this application did not go through.")
    return result


@app.post("/api/applications/{app_id}/outcome")
def outcome(app_id: str, body: dict = Body(...)):
    status = body.get("status")
    if status not in tracking.OUTCOMES:
        fail("Unknown status.")
    with state.db() as connection:
        return tracking.record_outcome(connection, state.folder(), app_id, status,
                                       body.get("reference"), state.now())


SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")


@app.get("/api/letters/{job_id}/{folder_name}")
def letter(job_id: str, folder_name: str):
    if not folder_name.startswith(job_id + "-") or not re.fullmatch(r"[\w][\w.-]*", folder_name) \
            or ".." in folder_name:
        fail("Unknown letter.", 404)
    path = state.folder() / "writer" / "out" / folder_name / "report.json"
    if not path.is_file():
        fail("Unknown letter.", 404)
    data = state.loads(path.read_text("utf-8"), {})
    assembled = [d for d in data.get("drafts", []) if d.get("attempt") == "assembled"]
    if not assembled:
        return {"paragraphs": [], "problems": ["No finished letter in this run."]}
    slots = {}
    for d in data["drafts"]:
        slot = str(d.get("slot", ""))
        if slot.count(":") == 2 and d.get("text"):
            if d.get("attempt") == "fallback":
                slots.setdefault(d["text"].strip(), (slot, "backup"))
            elif not d.get("problems") and d.get("score") is not None:
                slots.setdefault(d["text"].strip(), (slot, "model"))
    with state.db() as connection:
        verdicts = {r["text"]: dict(r) for r in connection.execute(
            "SELECT text, verdict, note FROM sentence_feedback WHERE folder=?", (folder_name,))}
    paragraphs = []
    for para in assembled[0]["text"]:
        sentences = []
        for sentence in SENTENCE.split(para):
            sentence = sentence.strip()
            if not sentence:
                continue
            slot, source = slots.get(sentence, ("", "model"))
            parts = slot.split(":")
            sentences.append({"text": sentence, "para": parts[1] if len(parts) == 3 else "",
                              "name": parts[2] if len(parts) == 3 else "", "source": source,
                              "feedback": verdicts.get(sentence)})
        paragraphs.append(sentences)
    return {"paragraphs": paragraphs, "problems": assembled[0].get("problems", []),
            "style": assembled[0].get("style", []), "provider": data.get("provider"),
            "seconds": data.get("seconds"), "job": data.get("job", {})}


@app.post("/api/feedback")
def feedback(body: dict = Body(...)):
    verdict = body.get("verdict")
    if verdict not in ("keep", "edit", "cut", "no"):
        fail("Verdict must be keep, edit, cut or no.")
    text, note = str(body.get("text", ""))[:600], str(body.get("note") or "")[:600]
    folder_name, job_id = str(body.get("folder", "")), str(body.get("job_id", ""))
    if not text or not folder_name.startswith(job_id + "-") \
            or not re.fullmatch(r"[\w][\w.-]*", folder_name) or ".." in folder_name:
        fail("Missing sentence.")
    with state.db() as connection:
        connection.execute("DELETE FROM sentence_feedback WHERE folder=? AND text=?",
                           (folder_name, text))
        connection.execute(
            "INSERT INTO sentence_feedback(job_id, folder, para, name, text, verdict, note, at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (job_id, folder_name, body.get("para"), body.get("name"), text, verdict, note,
             state.now()))
    if verdict in ("keep", "edit") and body.get("name") in crystalbank.KINDS:
        report = state.loads((state.folder() / "writer" / "out" / folder_name /
                              "report.json").read_text("utf-8"), {})
        title, _, company = str(report.get("job") or "").partition(" — ")
        crystalbank.save(state.folder(), {"company": company, "title": title},
                         [{"source": "model", "name": body["name"], "story": body.get("story", ""),
                           "text": note if verdict == "edit" and note else text}])
    return {"ok": True}


@app.get("/api/files/{app_id}/{name}")
def file(app_id: str, name: str):
    path = _safe_file(state.folder() / "applications", app_id, name)
    if path is None:
        fail("Not found.", 404)
    if path.suffix.lower() in (".pdf", ".docx"):  # a name that says what it is
        return _serve_file(path, filename=naming.display_name(path))
    return _serve_file(path)


@app.get("/api/letterfile/{folder_name}/{name}")
def letter_file(folder_name: str, name: str):
    path = _safe_file(state.folder() / "writer" / "out", folder_name, name)
    if path is None or path.suffix.lower() != ".pdf":
        fail("Not found.", 404)
    return _serve_file(path)


# --- tasks, settings, profile --------------------------------------------------------------


# --- automatic applying --------------------------------------------------------------------


@app.get("/api/queue")
def queue_status():
    return autopilot.status()


@app.post("/api/queue/auto")
def queue_auto(body: dict = Body(...)):
    try:
        result = autopilot.set_auto(bool(body.get("on")), consent=bool(body.get("consent")))
    except ValueError as error:
        fail(str(error))
    tasks.wake()
    return result


@app.post("/api/queue/{app_id}/retry")
def queue_retry(app_id: str):
    # "Try again" on a send that showed no confirmation means it did not go through: clear that
    # unconfirmed attempt so the duplicate guard lets the new send happen.
    with state.db() as connection:
        connection.execute("DELETE FROM submission_attempts WHERE application_id = ? AND "
                           "state = 'uncertain'", (app_id,))
    try:
        result = autopilot.retry(app_id)
    except ValueError as error:
        fail(str(error))
    campaign.retry_item(app_id)
    return result


@app.get("/api/form-answers")
def form_answers():
    return formanswers.load()


@app.post("/api/form-answers")
def form_answers_save(body: dict = Body(...)):
    if "question" in body:
        return formanswers.save_bank_answer(str(body["question"]), str(body.get("value", "")))
    return formanswers.save(body.get("values") or {})


@app.post("/api/jobbank")
def jobbank_collect(body: dict = Body(default={})):
    """Read Canada's Job Bank for jobs whose employer asked to hire a foreign worker."""
    return {"task": tasks.add("jobbank", "CA", {"provinces": body.get("provinces"),
                                              "pages": body.get("pages") or 1,
                                              "abroad_only": body.get("abroad_only", True)})}


@app.get("/api/email-auto")
def email_auto():
    return policy.load(state.folder()).get("dashboard", {}).get("email_auto", {"on": False})


@app.post("/api/email-auto")
def email_auto_set(body: dict = Body(...)):
    on = bool(body.get("on"))
    current = email_auto()
    fresh.save(state.folder(), email_auto={**current, "on": on, "changed_at": state.now()})
    return email_auto()


@app.post("/api/run/mail")
def run_mail(body: dict = Body(...)):
    """Open the prepared application email as a Mail draft, attachments included. Mail shows
    it; the candidate reads it and presses Send. Nothing is sent from here."""
    app_id = str(body.get("app_id", ""))
    root = (state.folder() / "applications").resolve()
    path = (root / app_id / "email.json").resolve()
    if not path.is_relative_to(root) or not path.is_file():
        fail("No email is ready for this application.", 404)
    from . import mailer  # noqa: PLC0415

    try:
        mailer.open_draft(json.loads(path.read_text("utf-8")), root)
    except RuntimeError as error:
        fail(str(error))
    return {"ok": True}


# --- applying runs ---------------------------------------------------------------------------


@app.get("/api/run")
def run_status():
    return campaign.status()


@app.post("/api/run/start")
def run_start(body: dict = Body(default={})):
    try:
        return campaign.start(body.get("per_country") or campaign.DEFAULT_PER_COUNTRY,
                              body.get("countries"), body.get("program"),
                              body.get("per_company") or 2, body.get("any_role", True))
    except PermissionError:
        fail("Turn on automatic sending first.", 409)
    except ValueError as error:
        fail(str(error))


@app.get("/api/batches")
def batch_list(size: int = 0, per_company: int = 0, place: str = ""):
    """Every found job, best chance first, in batches that can be run one at a time; `place`
    keeps one country (CA) or one part of it (GB-SCT)."""
    return campaign.batches(size or None, per_company or None, place=place[:8] or None)


@app.post("/api/batches/start")
def batch_start(body: dict = Body(default={})):
    try:
        return campaign.start_batch(body.get("ids"), body.get("size"), body.get("per_company"),
                                    place=str(body.get("place") or "")[:8] or None)
    except PermissionError:
        fail("Turn on automatic sending first.", 409)
    except ValueError as error:
        fail(str(error))


@app.post("/api/run/stop")
def run_stop():
    return campaign.stop()


@app.post("/api/run/resume")
def run_resume():
    return campaign.resume()


@app.post("/api/applications/{app_id}/answer-inline")
def answer_inline(app_id: str, body: dict = Body(...)):
    """The candidate answers parked questions, or edits an AI answer, inline
    (Bit 10): banked with candidate provenance where safe, merged into the
    session so an open form fills it live and nothing is re-asked. This never
    sends anything; Submit stays the candidate's."""
    from .. import inline

    answers = {str(k): str(v) for k, v in (body.get("answers") or {}).items()}
    if not answers:
        fail("Give at least one answer.")
    return inline.answer(state.folder(), app_id, answers)


@app.get("/api/applications/{app_id}/trust-check")
def trust_check(app_id: str):
    """The Bit 18 pre-submit trust check: every answer with provenance,
    blockers, warnings, duplicates, attachments and declarations.
    Information only — it never submits anything."""
    from .. import trustcheck

    # F1 (bit82): a deleted/stale/unknown application must refuse
    # plainly like its neighbours, never default to "Ready to submit".
    if not re.fullmatch(r"[\w][\w.-]*", app_id) or ".." in app_id:
        fail("Unknown application.", 404,
             error_code="unknown_application")
    try:
        folder = state.folder()
    except ValueError as error:
        fail(str(error))
    known = (folder / "applications" / app_id).is_dir()
    if not known:
        try:
            with state.db() as connection:
                known = connection.execute(
                    "SELECT 1 FROM applications WHERE id=?",
                    (app_id,)).fetchone() is not None
        except Exception:  # noqa: BLE001 - no readable record: unknown
            known = False
    if not known:
        fail("Unknown application.", 404,
             error_code="unknown_application")
    check = desk.trust_for(app_id)
    return {**check, "export": trustcheck.export_markdown(check)}


@app.post("/api/filler/decline/{app_id}")
def filler_decline(app_id: str, request: Request, body: dict = Body(...)):
    """From the Visaly panel: decline a waiting job, with a reason."""
    if not handoff.known(request.headers.get("x-visaly")) or not handoff.APP_ID.fullmatch(app_id):
        fail("Not found.", 404)
    try:
        return decline.decline(app_id, body.get("reason"), body.get("note"))
    except ValueError as error:
        fail(str(error))


@app.get("/api/decline-reasons")
def decline_reasons():
    return {"reasons": decline.reasons()}


@app.post("/api/applications/{app_id}/decline")
def decline_application(app_id: str, body: dict = Body(...)):
    """The candidate declines this job, with a reason: it leaves the desk and is not sent."""
    try:
        return decline.decline(app_id, body.get("reason"), body.get("note"))
    except ValueError as error:
        fail(str(error))


@app.post("/api/applications/{app_id}/decline/undo")
def undo_decline(app_id: str):
    try:
        return decline.take_back(app_id)
    except ValueError as error:
        fail(str(error))


@app.post("/api/applications/{app_id}/dismiss")
def dismiss_application(app_id: str):
    """Set this application aside. Idempotent; a new run can revive it."""
    try:
        return fresh.dismiss(app_id)
    except ValueError as error:
        fail(str(error))


@app.post("/api/run/answer")
def run_answer(body: dict = Body(...)):
    """Save the candidate's answers to a form's questions, then send that application again."""
    from .. import inline

    app_id = str(body.get("app_id", ""))
    answers = {str(k): str(v) for k, v in (body.get("answers") or {}).items() if str(v).strip()}
    if not app_id or not answers:
        fail("Give at least one answer.")
    result = inline.answer(state.folder(), app_id, answers)
    try:
        autopilot.retry(app_id)
    except ValueError as error:
        fail(str(error))
    campaign.retry_item(app_id)
    return {"saved": len(result["saved"]), "answers": result["saved"],
            "status": result["status"]}


@app.get("/api/tasks")
def task_list():
    try:
        folder = state.folder()
    except ValueError:
        return []  # no candidate yet: the dashboard polls from first load
    return tasks.listing(60, since=fresh.settings(folder)["activity_since"])


@app.post("/api/tasks/{task_id}/cancel")
def task_cancel(task_id: str):
    # F2 (bit82): report what cancel actually did; a task that does
    # not exist is a plain 404, never ok:true.
    result = tasks.cancel(task_id)
    if result.get("status") == "unknown":
        fail("Unknown task.", 404, error_code="unknown_task")
    return {"ok": bool(result.get("cancelled")), **result}


@app.get("/api/settings")
def settings():
    data = policy.load(state.folder())
    from .. import hosts

    return {"submission": data.get("submission", {}), "discovery": data.get("discovery", {}),
            "schedule": data.get("schedule", {}), "sources": source_list(),
            "writer": data.get("writer", "codex"), "writers": hosts.available(),
            "places": data.get("targets", {}).get("cities") or [],
            "countries": fresh.settings(state.folder())["countries"],
            "country_choices": [{"code": code, "name": places.COUNTRY_NAMES.get(code, code)}
                                for code in country_choices()],
            "system": "windows" if keystore.windows() else "mac" if sys.platform == "darwin" else "other",
            "key_commands": {name: keystore.store_command("visaly-adzuna", name)
                             for name in ("app_id", "app_key")}}


@app.get("/api/writers")
def writers_view():
    """Codex, Claude and the local writer: found, signed in, ready (checked again each time)."""
    from .. import keystore  # noqa: PLC0415

    folder = firstrun.current()[1]
    return {"writers": firstrun.writer_details(), "chosen": policy.load(folder).get("writer") if folder else None,
            "system": "windows" if keystore.windows() else "mac" if sys.platform == "darwin" else "other"}


@app.post("/api/writers/local/setup")
def writers_local_setup():
    return {"task": tasks.add("local_setup")}


@app.post("/api/settings/writer")
def settings_writer(body: dict = Body(...)):
    choice = body.get("writer")
    if choice not in ("codex", "claude", "local"):
        fail("Writer must be codex, claude or local.")
    folder = state.folder()
    data = policy.load(folder)
    data["writer"] = choice
    policy.save(folder, data)
    return {"writer": choice}


@app.post("/api/settings/places")
def settings_places(body: dict = Body(...)):
    """Preferred places: cities, or a region such as Scotland. Employers there are checked
    for job boards first."""
    given = body.get("places") or []
    if isinstance(given, str):
        given = given.split(",")
    return {"places": firstrun.set_places(state.folder(), given)}


def country_choices():
    from .. import places as engine_places  # noqa: PLC0415

    return list(engine_places.COUNTRY_NAMES)


@app.post("/api/settings/countries")
def settings_countries(body: dict = Body(...)):
    """The countries to work in, in order: searched, checked for employer boards, shown first."""
    try:
        return {"countries": firstrun.set_countries(state.folder(), body.get("countries") or [])}
    except ValueError as error:
        fail(str(error))


@app.post("/api/settings/discovery")
def settings_discovery(body: dict = Body(...)):
    folder = state.folder()
    data = policy.load(folder)
    allowed = {"remote_only", "roles_only", "allow_unspecified", "countries"}
    data.setdefault("discovery", {}).update({k: v for k, v in body.items() if k in allowed})
    policy.save(folder, data)
    return data["discovery"]


# --- learned form structure (Bit 9): structure only, sharing opt-in and file-based ---

# --- self-update (Bit 67): check on launch + periodically, opt-in auto-apply ---

@app.get("/api/update")
def update_status():
    from .. import selfupdate
    return selfupdate.status(check_if_stale=True)


@app.post("/api/update/check")
def update_check():
    from .. import selfupdate
    return selfupdate.check()


@app.post("/api/update/mode")
def update_mode(body: dict = Body(...)):
    from .. import selfupdate
    try:
        selfupdate.set_mode(str(body.get("mode") or ""))
    except ValueError as error:
        fail(str(error))
    return selfupdate.status()


@app.post("/api/update/apply")
def update_apply():
    """Start applying in a detached helper: the refresh restarts this
    server, so the request cannot wait for its own answer. The UI
    polls /api/update for applying -> last_result proof."""
    import subprocess
    from .. import selfupdate
    current = selfupdate.status()
    if current.get("applying"):
        return {"ok": True, "applying": True,
                "message": "An update is already being applied."}
    if not current.get("can_apply"):
        checked = selfupdate.check()
        if not checked.get("can_apply"):
            fail(checked.get("message")
                 or "No update can be applied right now.")
    root = selfupdate.repo_root()
    env = dict(os.environ)
    env["PYTHONPATH"] = str(root / "src")
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen(
        [sys.executable, "-m", "ja.selfupdate", "apply"],
        cwd=str(root), env=env, stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kwargs)
    return {"ok": True, "applying": True,
            "message": "Updating Visaly. It restarts itself and "
                       "proves the new build; your data is backed "
                       "up first and untouched."}


@app.get("/api/settings/structure")
def settings_structure():
    return structure.summary(state.folder())


@app.post("/api/settings/structure/sharing")
def settings_structure_sharing(body: dict = Body(...)):
    return structure.set_sharing(state.folder(), bool(body.get("on")))


@app.get("/api/settings/structure/export-preview")
def settings_structure_preview():
    try:
        return structure.export_preview(state.folder())
    except ValueError as error:
        fail(str(error))


@app.post("/api/settings/structure/export")
def settings_structure_export():
    """The pack itself, for the candidate to save as a file. Nothing is uploaded."""
    try:
        return structure.export_pack(state.folder())
    except ValueError as error:
        fail(str(error))


@app.post("/api/settings/structure/import")
def settings_structure_import(body: dict = Body(...)):
    try:
        return structure.import_pack(state.folder(), body.get("pack") or {})
    except ValueError as error:
        fail(str(error))


@app.post("/api/settings/structure/forget")
def settings_structure_forget(body: dict = Body(...)):
    try:
        if body.get("all"):
            return structure.forget(state.folder())
        if body.get("host"):
            return structure.forget(state.folder(), str(body["host"]))
        fail("Choose a site, or all learned structure.")
    except ValueError as error:
        fail(str(error))


# --- first-run setup (the same steps as `ja setup`, inside the app) -------------------------


@app.get("/api/setup")
def setup_status():
    return firstrun.status()


@app.get("/api/setup/guide")
def setup_guide():
    from .. import setupchecks

    _, folder = firstrun.current()
    return setupchecks.overview(folder, firstrun.status())


@app.get("/api/setup/checks")
def setup_checks():
    """System-run quick tests with proof, for the welcome overview."""
    from .. import setupchecks

    _, folder = firstrun.current()
    return setupchecks.overview(folder, firstrun.status())


@app.post("/api/setup/checks")
def setup_checks_recheck(body: dict = Body(default={})):
    from .. import setupchecks

    if body:
        fail("Nothing to choose here — Visaly runs the checks itself.")
    _, folder = firstrun.current()
    return setupchecks.overview(folder, firstrun.status(), force=True)


@app.post("/api/setup/guide/done")
def setup_guide_done(body: dict = Body(...)):
    from .. import setupguide

    try:
        return setupguide.mark(str(body.get("step") or ""), done=bool(body.get("done", True)))
    except ValueError as error:
        fail(str(error))


@app.get("/api/setup/extension")
def setup_extension_status():
    from .. import extension_place

    # Before a profile exists there is no candidate folder yet; the card
    # must still show (its absence was the reported confusion).
    _, folder = firstrun.current()
    return extension_place.status(folder)


@app.post("/api/setup/extension/place")
def setup_extension_place(body: dict = Body(default={})):
    """Portal guide, prepare only: stage/build the extension, copy its
    folder path, remember the chosen profile, hand back the pairing
    code. This NEVER opens Chrome — polling, step changes, check-again
    and re-entering the screen all land here or on the status read, so
    the browser cannot pop up by itself. The only request value is an
    optional profile directory, validated against Chrome's own
    enumerated profiles; nothing else reaches a command or a path."""
    from .. import extension_place

    if set(body) - {"profile_directory"}:
        fail("Nothing to choose here — Visaly does this step itself.")
    profile = body.get("profile_directory")
    if profile is not None and not isinstance(profile, str):
        fail("Choose one of your Chrome profiles.")
    _, folder = firstrun.current()
    return extension_place.prepare(folder, profile_directory=profile)


@app.post("/api/setup/extension/prepare-folder")
def setup_extension_prepare_folder(body: dict = Body(default={})):
    """Guide Step 1: make the Visaly-extension folder on this
    computer, verify it, copy its path. Nothing downloads, nothing
    uploads, Chrome never opens."""
    from .. import extension_place

    if body:
        fail("Nothing to choose here — Visaly makes the folder itself.")
    _, folder = firstrun.current()
    return extension_place.prepare_folder(folder)


@app.post("/api/setup/extension/show-folder")
def setup_extension_show_folder(body: dict = Body(default={})):
    """Explicit "Show me the folder" click only: reveal the ready
    Visaly-extension folder in Finder/File Explorer, selected."""
    from .. import extension_place

    _explicit_click(body, "explicit_show",
                    "The folder window opens only from the "
                    "“Show me the folder” button.")
    _, folder = firstrun.current()
    return extension_place.show_folder(folder, explicit=True)


@app.post("/api/setup/extension/open")
def setup_extension_open(body: dict = Body(default={})):
    """The one explicit button: "Open Manage extensions in my Chrome".

    This is the only endpoint that launches Chrome, once per click,
    into the already-chosen profile. A current bundle sends the
    explicit flag; a stale bundle's click sends none and is still
    honoured (see _explicit_click) — the dashboard CSRF header the
    middleware requires is the proof this came from Visaly itself."""
    from .. import extension_place

    _explicit_click(body, "explicit_open",
                    "Chrome opens only from the “Open Manage extensions in my "
                    "Chrome” button.")
    _, folder = firstrun.current()
    return extension_place.open_manage_extensions(folder, explicit=True)


@app.post("/api/setup/extension/repair")
def setup_extension_repair(body: dict = Body(default={})):
    """Explicit "Repair Visaly in Chrome" click only: restage every
    Visaly-extension folder on the computer, then open Manage
    extensions in the chosen profile with the exact remove + Load
    unpacked clicks. No request value reaches a command or a path."""
    from .. import extension_place

    _explicit_click(body, "explicit_repair",
                    "Repair starts only from the "
                    "“Repair Visaly in Chrome” button.")
    _, folder = firstrun.current()
    return extension_place.repair(folder, explicit=True)


@app.post("/api/setup/extension/copy-path")
def setup_extension_copy_path(body: dict = Body(default={})):
    """Re-copy the Visaly-extension folder path. Opens nothing."""
    from .. import extension_place

    if body:
        fail("Nothing to choose here — Visaly does this itself.")
    _, folder = firstrun.current()
    return extension_place.copy_folder_path(folder)


@app.get("/api/setup/inference")
def setup_inference():
    from .. import infer
    return infer.state(state.folder())


@app.post("/api/setup/inference/facts")
def setup_inference_facts(body: dict = Body(...)):
    from .. import infer
    try:
        return infer.record_facts(state.folder(), body)
    except ValueError as error:
        fail(str(error))


@app.post("/api/setup/inference/confirm")
def setup_inference_confirm(body: dict = Body(...)):
    from .. import infer
    return infer.confirm(state.folder(), body.get("keys") or [])


@app.post("/api/setup/start")
def setup_start(body: dict = Body(...)):
    return firstrun.start(body.get("name"), body.get("email"))


@app.post("/api/setup/answers")
def setup_answers(body: dict = Body(...)):
    try:
        return firstrun.answers(body)
    except ValueError as error:
        # Salary refusals (F2) get their own stable code; the plain
        # words and the detail string are unchanged.
        fail(str(error), error_code="salary_invalid"
             if "salary" in str(error).lower() else "answers_invalid")


@app.post("/api/setup/profile")
def setup_profile():
    return firstrun.build_profile()


@app.get("/api/setup/profile/status")
def setup_profile_status():
    """Lightweight build heartbeat: never probes writers/readiness,
    so the waiting clock and stage stay truthful (Bit 76)."""
    return {"build": firstrun.build_status()}


@app.post("/api/setup/profile/cancel")
def setup_profile_cancel():
    try:
        return firstrun.cancel_build()
    except ValueError as error:
        fail(str(error), error_code="profile_cancel_failed")


@app.post("/api/setup/profile/manual")
def setup_profile_manual(body: dict = Body(default={})):
    """One role and one achievement typed by hand (Bit 59): the recovery
    path when documents or the writer could not build the profile. The
    draft is staged for the same check-and-confirm step as a writer one."""
    from .. import onboard  # noqa: PLC0415

    _candidate, folder = firstrun.current()
    if not folder:
        fail("Start with your name and email.")
    try:
        onboard.manual_profile(folder, body if isinstance(body, dict) else {})
        firstrun.mark_profile_built()
    except ValueError as error:
        fail(str(error))
    return firstrun.status()


@app.post("/api/setup/confirm")
def setup_confirm(body: dict = Body(...)):
    return firstrun.confirm(str(body.get("digest") or ""))


@app.post("/api/setup/skip")
def setup_skip():
    try:
        return firstrun.skip()
    except ValueError as error:
        fail(str(error))


@app.post("/api/setup/resume")
def setup_resume():
    return firstrun.resume()


@app.post("/api/setup/sending")
def setup_sending(body: dict = Body(...)):
    return firstrun.sending(bool(body.get("auto")))


@app.get("/api/profile")
def profile():
    from ..workflow import confirmed_profile

    with state.db() as connection:
        revision = confirmed_profile(connection)
    if not revision:
        return {"confirmed": False}
    data = json.loads(revision["profile_json"])
    keep = ("name", "headline", "location", "summary", "experience", "skills",
            "certifications", "education", "languages")
    return {"confirmed": True, "confirmed_at": revision["confirmed_at"],
            **{k: data[k] for k in keep if k in data}}


# --- assistant -----------------------------------------------------------------------------


@app.get("/api/chat")
def chat_history():
    return assistant.history()


@app.post("/api/chat")
def chat(body: dict = Body(...)):
    message = str(body.get("message", "")).strip()
    if not message:
        fail("Say something first.")
    return assistant.talk(message)


# --- older addresses for opening a form: all go to Visaly's browser now -------------------


@app.post("/api/tabs/{app_id}/open")
def tab_open(app_id: str):
    return handoff_fill(app_id)


@app.post("/api/browser/open")
def browser_open(body: dict = Body(...)):
    if not body.get("app_id"):
        fail("Open an application's form from the Application desk.", 410)
    return handoff_fill(str(body["app_id"]))


# --- the app itself (PWA) ------------------------------------------------------------------


@app.get("/{path:path}")
def spa(path: str):
    target = (STATIC / path).resolve()
    if path and target.is_relative_to(STATIC.resolve()) and target.is_file():
        headers = {"Cache-Control": "no-cache"} if path in ("sw.js", "manifest.webmanifest") \
            else {}
        return FileResponse(target, headers=headers)
    if path.startswith(("assets/", "api/", "flags/")):  # a stale file name must fail, not get the app
        fail("Not found.", 404)
    index = STATIC / "index.html"
    if not index.is_file():
        return _error_response(503, "The web app isn't built yet: run `npm run build` in "
                                    "web/.")
    return FileResponse(index, headers={"Cache-Control": "no-cache"})


def _running():
    """True when Visaly already answers on its port (started earlier, or by another window)."""
    import socket  # noqa: PLC0415

    with socket.socket() as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", PORT)) == 0


def _open_later(url, seconds=4):
    """Open the dashboard once, in the chosen Chrome profile only.
    No validated profile = no launch (a bare launch shows Chrome's
    picker/sign-up window); single-flight stops repeats."""
    def show():
        try:
            from .. import desktop_launch  # noqa: PLC0415

            result = desktop_launch.open_dashboard()
            if not result.get("opened") and not result.get("already_open"):
                print(result.get("error") or
                      f"Visaly is running at {url}. Open it in your Chrome.")
        except Exception:  # noqa: BLE001
            print(f"Visaly is running at {url}. Open it in your Chrome.")

    threading.Timer(seconds, show).start()


def main():
    """`visaly`: start the dashboard on this computer and open it in the browser. When it is
    already running, only open it. `--no-browser` starts it without opening a window
    (`python -m ja.web.app` never opens one)."""
    desktop.ensure_std_streams()
    args = sys.argv[1:]
    show = "--open" in args or (Path(sys.argv[0]).stem.lower() == "visaly" and "--no-browser" not in args)
    args = [a for a in args if a not in ("--open", "--no-browser")]
    rerun = desktop.utf8_rerun("ja.web.app", [*args, *(["--open"] if show else ["--no-browser"])])
    if rerun is not None:
        raise SystemExit(rerun)
    # Bit 28: refuse a broken start with a plain reason (data newer
    # than the code, corrupt database, missing files). Candidate
    # folder is checked when one is current; first run passes.
    from .. import release as _release  # noqa: PLC0415
    from ..db import candidate_root as _candidate_root  # noqa: PLC0415
    from ..db import data_root as _data_root  # noqa: PLC0415
    _folder = None
    _current = _data_root() / ".current"
    if _current.is_file():
        try:
            _folder = _candidate_root(_current.read_text("utf-8").strip())
        except (ValueError, OSError):
            _folder = None
    _checks = _release.health(_folder)
    if not all(ok for ok, _ in _checks):
        for ok, message in _checks:
            print(("OK  " if ok else "STOP") + " " + message)
        print("Visaly did not start, so nothing could be damaged. "
              "Fix the STOP line above, then start Visaly again.")
        raise SystemExit(2)
    if _folder is not None:  # Bit 33: newer shipped form database imports itself
        from .. import formdb as _formdb  # noqa: PLC0415
        _formdb.ensure_current(_folder)
    url = f"http://127.0.0.1:{PORT}"
    if _running():
        # Bit 51: "already running" must mean THIS build, proven by
        # identity. An old Visaly still holding the port after an
        # update is stopped (only when verifiably Visaly's own) and
        # restarted; a foreign program is never touched.
        from .. import desktop_launch as _launch  # noqa: PLC0415
        seen = _launch.probe_server(url)
        if seen["state"] == "current":
            print(f"Visaly is already running: {url} "
                  f"(build {seen.get('build')})")
            if show:
                _open_later(url, 0)
            return
        if seen["state"] in ("stale", "other"):
            ensured = _launch.ensure_current_server(
                url=url, start_if_down=False)
            if ensured.get("server_ready"):
                print("Restarted the old Visaly. The new Visaly is "
                      f"answering at {url} and proved build "
                      f"{ensured.get('build')}.")
                if show:
                    _open_later(url, 0)
                return
            print(ensured.get("error")
                  or "Visaly could not restart the old copy.")
            raise SystemExit(2)
    import uvicorn  # noqa: PLC0415
    try:  # Bit 77 port registry: who the newest server is
        from .. import desktop_launch as _launch2
        from .handoff import EXTENSION_BUILD as _build_stamp
        _launch2.write_server_registry(url, _build_stamp,
                                       pid=__import__("os").getpid())
    except Exception as error:
        # Bit 84: the registry is how the next launch finds this
        # server; failing to write it is named in the server log.
        print(f"Visaly could not record its server registry: {error}")

    print(f"Visaly is starting at {url} (keep this window open while you use it; Ctrl+C stops it).")
    if show:
        _open_later(url)
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
