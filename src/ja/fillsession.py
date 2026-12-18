"""Resumable fill sessions: login whenever, fill automatically (Muse Visaly Bit 1).

A form behind a login used to park in memory for thirty minutes and then need a
manual retry. A fill session is the durable record that replaces that: one row
per application in the candidate's own database, with a small state machine

    ready -> filling -> waiting-login / waiting-user -> filling -> verifying
          -> done / parked / expired

so the thread survives the browser closing, the app restarting, or the
candidate signing in an hour (or a week) later. The helper in Visaly's browser
keeps watching the gated page with a slowing poll, and any later page load in
that browser is offered the waiting sessions again; either way, once the
candidate has signed in themselves, filling resumes from the saved answers
without re-asking answered questions. Visaly never types a password or a code,
never gets past a robot check, and never presses Submit: a gate is a state the
candidate clears, not an error.

Nothing here stores a credential. Prepared answers are the candidate's own form
answers, already kept with the application in answers.json; the session keeps a
copy so resume does not depend on that file alone. When the candidate's
database is unavailable (a bare folder in tests), every function degrades to a
no-op returning None/[] rather than stopping a form being filled.
"""

import hashlib
import json
import re
import secrets
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from . import db, ledger as ledger_mod, steps as steps_mod, trustcheck

STATES = ("ready", "filling", "waiting-login", "waiting-user", "verifying",
          "done", "parked", "expired")
WAITING = ("waiting-login", "waiting-user")
# A waiting session is kept for a week: long enough for "I will sign in at the
# weekend", short enough that a forgotten form does not wake up months later.
# The answers themselves stay in the answer bank either way.
KEEP_DAYS = 7
CLAIM_SECONDS = 600  # one resume at a time; a closed browser frees it after this

# What the candidate is told, once, per gate. Plain words, no nagging.
REASONS = {
    "signin": "Sign in with your own account: Visaly fills in the form by itself "
              "once you have, whenever that is.",
    "sso": "This site signs you in through another service. Finish that sign-in "
           "yourself: Visaly fills in the form by itself once you are back.",
    "two_factor": "This site asks for a code only you can give. Enter it yourself: "
                  "Visaly fills in the form by itself once you are through.",
    "email_code": "This site has emailed you a code or a link. Use it yourself: "
                  "Visaly fills in the form by itself once you are through.",
    "create_account": "This site asks you to make an account first. Make it "
                      "yourself: Visaly fills in the form by itself once you are in.",
    "session_expired": "This site signed you out. Sign in again yourself: Visaly "
                       "carries on filling the form by itself once you have.",
    "wrong_account": "This site is signed in with an account that does not look "
                     "like yours. Check it, and sign in with your own account: "
                     "Visaly fills in the form by itself once you have.",
    "gate": "This site asks for your email first, to make you an account. Enter "
            "it and continue yourself: Visaly fills in the form once it opens.",
    "robot": "This site shows a robot check. Complete it yourself: Visaly fills "
             "in the form by itself once it opens.",
    "consent": "This site asks for your consent before its form. Give it there "
               "yourself if you agree: Visaly fills in the form by itself after.",
}
# Gates that are the candidate's account to clear, vs a step only they can take.
LOGIN_GATES = {"signin", "sso", "two_factor", "email_code", "create_account",
               "session_expired", "wrong_account", "gate"}

_PATTERNS = [
    ("session_expired", r"session (has )?expired|you (have been|were) (signed|logged) out|"
                        r"please (sign|log) in again|timed out.*(sign|log) in"),
    ("two_factor", r"two[- ]factor|2fa|authenticator|one[- ]time (code|passcode)|"
                   r"verification code|security code|enter the code|otp\b"),
    ("email_code", r"check your (e-?mail|inbox)|we (have )?sent you (a|an) (code|link|e-?mail)|"
                   r"magic link|sign[- ]in link|verify your e-?mail"),
    ("create_account", r"create (an |your )?account|register (for|an account)|"
                       r"sign up (to|for|with)|join (now|us)|new (user|candidate)\?"),
    ("sso", r"single sign[- ]on|\bsso\b|sign in with (google|microsoft|apple|linkedin)|"
            r"continue with (google|microsoft|apple|linkedin)|okta|auth0|onelogin"),
    ("signin", r"sign in|log in|login|anmelden|se connecter|inloggen|accedi|iniciar sesi"),
]


def classify(url="", title="", text="", has_password=False, hint=""):
    """What kind of gate a page is, from its address, title and visible words.

    Returns a gate kind from REASONS, or "" when the page is not a gate. The
    helper classifies in the page and sends only the kind; this is the same
    reading for the automatic walker, which has the title and address. A
    password box is always a sign-in of some kind, never filled."""
    if hint in REASONS:
        return hint
    haystack = " ".join([str(url or ""), str(title or ""), str(text or "")[:3000]]).lower()
    for kind, pattern in _PATTERNS:
        if re.search(pattern, haystack):
            # an account-creation page that also asks a password is still the
            # candidate making an account, not a plain sign-in
            return kind
    if has_password:
        return "signin"
    return ""


def state_for_gate(kind):
    return "waiting-login" if kind in LOGIN_GATES else "waiting-user"


def _now():
    return datetime.now(UTC)


def _stamp(moment):
    return moment.isoformat(timespec="seconds")


def _parse(stamp):
    try:
        return datetime.fromisoformat(str(stamp))
    except ValueError:
        return None


def _row(record):
    if record is None:
        return None
    out = dict(record)
    for name in ("answers", "filled", "parked"):
        try:
            out[name] = json.loads(out.pop(f"{name}_json") or ("{}" if name == "answers" else "[]"))
        except ValueError:
            out[name] = {} if name == "answers" else []
    try:
        out["ledger"] = json.loads(out.pop("ledger_json", None) or "{}")
    except ValueError:
        out["ledger"] = {}
    try:
        out["steps"] = json.loads(out.pop("steps_json", None) or "{}")
    except ValueError:
        out["steps"] = {}
    return out


def row_dict(record):
    """A fill_sessions row as the plain dict every surface reads."""
    return _row(record)


def _available(folder):
    return folder is not None and (folder / "profile.db").is_file()


def _clean_answers(answers):
    """Prepared answers worth keeping with the session: label -> words, bounded,
    and never anything that looks like a password or a code."""
    private = re.compile(r"password|passcode|\botp\b|one[- ]time|verification code|"
                         r"security code|captcha|token", re.IGNORECASE)
    out = {}
    for label, value in list((answers or {}).items())[:200]:
        label, value = str(label)[:300], str(value)
        if label and value.strip() and not private.search(label):
            out[label] = value[:8000]
    return out


def start(folder, app_id, url, answers=None, portal=""):
    """A session for this application, ready to fill. Re-opening a form reuses
    its session (answers merged, expiry renewed) instead of starting a second
    thread for the same application."""
    if not _available(folder) or not app_id:
        return None
    host = (urlsplit(str(url or "")).hostname or "").lower()
    now, expires = _now(), _now() + timedelta(days=KEEP_DAYS)
    try:
        with db.transaction(folder) as connection:
            old = _row(connection.execute(
                "SELECT * FROM fill_sessions WHERE app_id = ?", (app_id,)).fetchone())
            merged = {**(old["answers"] if old else {}), **_clean_answers(answers)}
            held_until = _parse(old.get("claim_until")) if old else None
            if old and old["state"] in ("filling", "verifying") \
                    and old.get("claim_token") and held_until \
                    and held_until >= _now():
                # A live claim is another tab/run mid-fill: re-opening
                # must not reset it to ready and steal its lease. Merge
                # the fresh answers and leave state/claim exactly as-is.
                connection.execute(
                    "UPDATE fill_sessions SET answers_json = ?,"
                    " updated_at = ?, expires_at = ? WHERE app_id = ?",
                    (json.dumps(merged, ensure_ascii=False),
                     _stamp(now), _stamp(expires), app_id))
                return get(folder, app_id, connection=connection)
            connection.execute(
                "INSERT INTO fill_sessions (app_id, state, url, host, portal, answers_json,"
                " filled_json, parked_json, created_at, updated_at, expires_at)"
                " VALUES (?, 'ready', ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(app_id) DO UPDATE SET state = 'ready', gate_kind = NULL,"
                " reason = NULL, url = excluded.url, host = excluded.host,"
                " portal = excluded.portal, answers_json = excluded.answers_json,"
                " claim_token = NULL, claim_until = NULL,"
                " updated_at = excluded.updated_at, expires_at = excluded.expires_at",
                (app_id, str(url or ""), host, str(portal or ""),
                 json.dumps(merged, ensure_ascii=False),
                 json.dumps(old["filled"] if old else []),
                 json.dumps(old["parked"] if old else []),
                 _stamp(now), _stamp(now), _stamp(expires)))
            return get(folder, app_id, connection=connection)
    except Exception:  # noqa: BLE001 - a session record never stops a form being filled
        return None


def get(folder, app_id, connection=None):
    if not _available(folder):
        return None
    try:
        if connection is not None:
            return _row(connection.execute(
                "SELECT * FROM fill_sessions WHERE app_id = ?", (app_id,)).fetchone())
        with db.reading(folder) as read:
            return _row(read.execute(
                "SELECT * FROM fill_sessions WHERE app_id = ?", (app_id,)).fetchone())
    except Exception:  # noqa: BLE001
        return None


def _update(folder, app_id, **fields):
    if not _available(folder):
        return None
    fields["updated_at"] = _stamp(_now())
    names = ", ".join(f"{name} = ?" for name in fields)
    try:
        with db.transaction(folder) as connection:
            connection.execute(f"UPDATE fill_sessions SET {names} WHERE app_id = ?",
                               (*fields.values(), app_id))
            return get(folder, app_id, connection=connection)
    except Exception:  # noqa: BLE001
        return None


_LEGAL = {
    "ready": {"ready", "filling", "waiting-login", "waiting-user",
              "done", "parked", "expired"},
    "filling": {"filling", "waiting-login", "waiting-user", "verifying",
                "done", "parked", "expired", "ready"},
    "waiting-login": {"waiting-login", "waiting-user", "filling",
                      "parked", "expired"},
    "waiting-user": {"waiting-user", "waiting-login", "filling",
                     "parked", "expired"},
    "verifying": {"verifying", "filling", "waiting-login",
                  "waiting-user", "done", "parked", "expired"},
    "done": {"done", "filling", "ready", "expired"},
    "parked": {"parked", "filling", "waiting-login", "waiting-user",
               "ready", "expired"},
    "expired": {"expired", "ready"},
}


def transition(folder, app_id, state, gate_kind=None, reason=None, step=None):
    """Move a session to a state. Waiting states renew the expiry (the week is
    counted from the last time the candidate was actually needed) and record
    whether the candidate has been told, so they are told once, not nagged.
    An illegal jump (expired -> filling, waiting -> done, parked -> done)
    is refused: the session is returned unchanged, so a stale caller can
    never resurrect or complete a form it does not hold."""
    if state not in STATES:
        raise ValueError(f"Unknown fill-session state {state!r}")
    current = get(folder, app_id)
    if current is None:
        return None
    if state not in _LEGAL.get(current["state"], set()):
        return current
    fields = {"state": state}
    if gate_kind is not None:
        fields["gate_kind"] = gate_kind or None
    if reason is not None:
        fields["reason"] = reason or None
    if step is not None:
        fields["step"] = str(step)[:200]
    if state in WAITING:
        fields["expires_at"] = _stamp(_now() + timedelta(days=KEEP_DAYS))
        fields["claim_token"] = None
        fields["claim_until"] = None
    return _update(folder, app_id, **fields)


def wait_for_candidate(folder, app_id, gate_kind, url=""):
    """Park at a gate: first-class waiting state with a plain reason. Returns
    (session, told_now): told_now is True only the first time for this gate, so
    the candidate is notified once."""
    kind = gate_kind if gate_kind in REASONS else "signin"
    session = get(folder, app_id)
    if session is None:
        session = start(folder, app_id, url)
    if session is None:
        return None, False
    told = not session.get("notified_at") or session.get("gate_kind") != kind
    fields = {"state": state_for_gate(kind), "gate_kind": kind, "reason": REASONS[kind],
              "expires_at": _stamp(_now() + timedelta(days=KEEP_DAYS)),
              "claim_token": None, "claim_until": None}
    if url:
        fields["url"] = str(url)
        fields["host"] = (urlsplit(str(url)).hostname or "").lower()
    if told:
        fields["notified_at"] = _stamp(_now())
    return _update(folder, app_id, **fields), told


def _parked_item(item, reason=""):
    """One parked box with the metadata the desk needs to let the
    candidate answer it inline (Bit 68): its type, the form's own
    options, why it parked. Labels/reasons only — never a value."""
    if not isinstance(item, dict):
        item = {"label": item}
    out = {"label": str(item.get("label") or "")[:300],
           "reason": str(item.get("reason") or reason or "")[:300]}
    for key in ("reason_code", "type"):
        if item.get(key):
            out[key] = str(item[key])[:40]
    if item.get("required") is not None:
        out["required"] = bool(item["required"])
    options = []
    for option in item.get("options") or []:
        text = str(option.get("text") if isinstance(option, dict)
                   else option or "").strip()
        if text:
            options.append(text[:120])
    if options:
        out["options"] = list(dict.fromkeys(options))[:30]
    return out


def record_result(folder, app_id, result):
    """How a fill attempt ended, kept with the session: filled labels, parked
    labels with reasons, and the state it leaves the session in. A gate result
    parks as waiting; a filled form is done; anything else is parked with its
    reason. Returns the session, or None when there is none."""
    if not isinstance(result, dict) or get(folder, app_id) is None:
        return None
    if result.get("signin"):
        kind = result.get("gate_kind") or (
            result.get("gate") if result.get("gate") in REASONS else "signin")
        session, _told = wait_for_candidate(folder, app_id, kind)
        return session
    # Candidate-only boxes are never "filled" by Visaly (Bit 62, defence in
    # depth behind fill.js): a declaration/signature/assessment/secret label
    # arriving in filled_labels is dropped, never recorded or trusted.
    candidate_only = re.compile(
        r"signature|sign here|assessment|password|passcode|\botp\b|"
        r"verification code|captcha", re.IGNORECASE)
    def _filled_label(label):
        label = str(label)[:300]
        return label if label and not candidate_only.search(label) \
            and not trustcheck.is_declaration(label) else None
    filled = [x for x in (_filled_label(x) for x in (result.get("filled_labels") or [])) if x]
    detail = {str(i.get("label")): i for i in result.get("parked") or []
              if isinstance(i, dict) and i.get("label")}
    parked = [_parked_item(detail.get(str(label)) or {"label": label},
                           (result.get("reasons") or {}).get(label))
              for label in (result.get("left") or [])][:100]
    for item in detail.values():  # parked detail the left list omitted
        if item["label"] not in {p["label"] for p in parked}:
            parked.append(_parked_item(item))
    # Completeness accounting (Bit 2): reconcile the three inventories here,
    # authoritatively, whatever the helper concluded. A form with a required
    # question parked, uninspectable or unaccounted for is never "done".
    summary = result.get("ledger") if isinstance(result.get("ledger"), dict) else None
    if isinstance(result.get("inventories"), dict):
        outcomes = {str(label): "filled" for label in filled}
        outcomes.update({str(k): str(v) for k, v in (result.get("reasons") or {}).items()})
        summary = ledger_mod.reconcile(result["inventories"], outcomes)["summary"]
    # Timing budget (Bit 5): how long finding and filling took, kept with the
    # ledger summary so a slow portal is on the record, not a mystery.
    timing = result.get("timing") if isinstance(result.get("timing"), dict) else None
    if timing:
        clean = {name: timing[name] for name in
                 ("find_ms", "fill_ms", "total_ms", "slow") if name in timing}
        summary = {**(summary or {}), "timing": clean}
    # Multi-step forms fill one step per attempt: merge with what earlier
    # attempts recorded, or step 2's result erases step 1's filled labels
    # and leaves step 1's parked labels blocking trust forever.
    prior = get(folder, app_id) or {}
    merged_filled = list(dict.fromkeys(
        [x for x in (_filled_label(x) for x in (prior.get("filled") or [])) if x]
        + filled))
    filled_set = set(merged_filled)
    parked = [p for p in parked if p["label"] not in filled_set]
    seen_parked = {p["label"] for p in parked}
    for item in prior.get("parked") or []:
        label = str(item.get("label") or "")[:300]
        if label and label not in filled_set and label not in seen_parked:
            parked.append(_parked_item(item))
            seen_parked.add(label)
    fields = {"filled_json": json.dumps(merged_filled[:200]),
              "claim_token": None, "claim_until": None}
    if summary:
        fields["ledger_json"] = json.dumps(summary, ensure_ascii=False)[:20000]
        by_label = {p["label"]: p for p in parked}
        for item in summary.get("parked") or []:
            label = str(item.get("label") or "")[:300]
            if label in by_label:  # enrich: type/options/reason_code
                rich = _parked_item(item)
                by_label[label].update(
                    {k: v for k, v in rich.items()
                     if k not in by_label[label] or k in
                     ("reason_code", "type", "options", "required")})
            elif label and label not in filled_set:
                parked.append(_parked_item(item))
    fields["parked_json"] = json.dumps(parked[:100])
    # Step graph (Bit 7): merge what this attempt saw into the session's
    # graph; a stale step or a review mismatch blocks "done" exactly as a
    # required unaccounted box does.
    graph = _merge_steps(folder, app_id, result.get("steps"))
    if graph:
        fields["steps_json"] = json.dumps(graph, ensure_ascii=False)[:30000]
        line = steps_mod.graph_summary(graph)
        if line:
            fields["step"] = line[:200]
    # Bit 18 trust facts the helper/walker observed on the page: which
    # files attached, declaration ticks and who ticked them, unresolved
    # validation. Kept with the step graph (labels only, no answers).
    if graph is not None or result.get("declarations") or result.get("attached"):
        graph = graph or steps_mod.new_graph()
        # Merge with earlier steps (Bit 62): a later step with no file box
        # or no declaration must not erase step 1's attached CV, needs-CV
        # or declaration facts; only a CV actually attached clears needs_cv.
        prior_facts = ((prior.get("steps") or {}).get("trust") or {})
        facts = {}
        attached = list(dict.fromkeys(
            [str(a)[:40] for a in (prior_facts.get("attached") or [])]
            + ([str(a)[:40] for a in result["attached"]]
               if isinstance(result.get("attached"), list) else [])))[:10]
        if attached or isinstance(result.get("attached"), list):
            facts["attached"] = attached
        if "CV" in attached:
            facts["needs_cv"] = False
        elif result.get("needs_cv") is not None:
            facts["needs_cv"] = bool(result["needs_cv"]) or bool(prior_facts.get("needs_cv"))
        elif "needs_cv" in prior_facts:
            facts["needs_cv"] = bool(prior_facts["needs_cv"])
        declarations = {}
        for d in (prior_facts.get("declarations") or []):
            if isinstance(d, dict) and d.get("label"):
                declarations[str(d["label"])[:300]] = {
                    "label": str(d["label"])[:300], "ticked": bool(d.get("ticked")),
                    "ticked_by": str(d.get("ticked_by") or "")[:30],
                    "required": d.get("required") is not False}
        if isinstance(result.get("declarations"), list):
            for d in result["declarations"]:
                if isinstance(d, dict) and d.get("label"):
                    declarations[str(d["label"])[:300]] = {
                        "label": str(d["label"])[:300],
                        "ticked": bool(d.get("ticked")),
                        "ticked_by": str(d.get("ticked_by") or "")[:30],
                        "required": d.get("required") is not False}
        if declarations:
            facts["declarations"] = list(declarations.values())[:20]
        validation = {}
        for v in (prior_facts.get("validation") or []):
            if isinstance(v, dict) and v.get("label") \
                    and str(v["label"])[:300] not in filled_set:
                validation[str(v["label"])[:300]] = {
                    "label": str(v["label"])[:300],
                    "message": str(v.get("message") or "")[:300]}
        if isinstance(result.get("validation"), list):
            for v in result["validation"]:
                if isinstance(v, dict) and v.get("label"):
                    validation[str(v["label"])[:300]] = {
                        "label": str(v["label"])[:300],
                        "message": str(v.get("message") or "")[:300]}
        if validation or isinstance(result.get("validation"), list):
            facts["validation"] = list(validation.values())[:20]
        if facts:
            graph["trust"] = {**(graph.get("trust") or {}), **facts}
            fields["steps_json"] = json.dumps(graph, ensure_ascii=False)[:30000]
    verdict = steps_mod.graph_verdict(graph) if graph else {"filled_ok": True}
    trust_blocked = bool(graph and (graph.get("trust") or {}).get("needs_cv"))
    if result.get("ok") and (not summary or summary.get("filled_ok", True)) \
            and verdict["filled_ok"] and not trust_blocked:
        fields.update(state="done", gate_kind=None, reason=None)
    elif result.get("ok"):
        names = ", ".join((summary or {}).get("required_unaccounted") or [])[:200]
        why = ("Some required boxes still need you"
               + (f": {names}" if names else "") + ".") if names else \
            "; ".join(verdict.get("reasons") or []) or \
            "Some required boxes still need you."
        fields.update(state="parked", reason=why[:300])
    else:
        # A route stop (Bit 6: already applied, closed, email-only, age gate,
        # paywall, geo wall) parks with its kind kept, so the card can say why.
        fields.update(state="parked",
                      gate_kind=(f"route:{result['route']}" if result.get("route") else None),
                      reason=str(result.get("why") or "The form could not be filled in.")[:300])
    return _update(folder, app_id, **fields)


def merge_answers(folder, app_id, answers, parked):
    """The candidate answered parked questions inline (Bit 10): their answers
    join the session's prepared answers and those questions leave the parked
    list, so a resumed or still-open form fills them and never re-asks."""
    if get(folder, app_id) is None:
        return None
    return _update(folder, app_id,
                   answers_json=json.dumps(_clean_answers(answers),
                                           ensure_ascii=False),
                   parked_json=json.dumps(list(parked or [])[:100],
                                          ensure_ascii=False))


def record_ledger(folder, app_id, summary):
    """Keep a step's ledger summary with its session (Bit 2), without moving
    the session's state: later steps replace it, the last one is the verdict."""
    if not isinstance(summary, dict) or get(folder, app_id) is None:
        return None
    return _update(folder, app_id,
                   ledger_json=json.dumps(summary, ensure_ascii=False)[:20000])


def _merge_steps(folder, app_id, reported):
    """Fold a reported step graph (or one step) into the session's graph.

    The helper reports the steps it has seen this visit; the walker reports
    its whole walk. Either way the stored graph is the union, in first-seen
    order, so resume after a closed browser still knows where the form got
    to. Labels/dispositions only — anything answer-shaped is dropped."""
    session = get(folder, app_id)
    if session is None:
        return None
    graph = session.get("steps") or steps_mod.new_graph()
    if not isinstance(reported, dict):
        return graph if graph.get("steps") else None
    seen = reported.get("steps") if isinstance(reported.get("steps"), list) else [reported]
    for step in seen[:steps_mod.MAX_GRAPH_STEPS]:
        if not isinstance(step, dict):
            continue
        fields = [{"label": label} for label in step.get("fields") or []]
        steps_mod.record_step(
            graph, url=step.get("url") or session.get("url") or "",
            title=step.get("title") or "", progress=step.get("progress") or {},
            fields=fields, dispositions=step.get("dispositions") or {},
            branches=step.get("branches") or {},
            timing_ms=step.get("timing_ms"), review=bool(step.get("review")))
    if isinstance(reported.get("review"), dict):
        graph["review"] = {k: reported["review"].get(k)
                           for k in ("matched", "mismatched", "not_shown", "clean")}
        # Bit 18: snapshot answer hashes at the moment the review page was
        # swept, so a later edit (candidate, worker refill or AI) is
        # flagged changed-since-review. Only a newly swept review (a new
        # swept_at) re-snapshots: re-reporting the old sweep after an edit
        # must not quietly clear the flag.
        swept_at = reported["review"].get("swept_at")
        old = graph.get("review_snapshot") or {}
        if swept_at and swept_at != old.get("swept_at"):
            graph["review_snapshot"] = {
                "swept_at": str(swept_at)[:40],
                "hashes": trustcheck.snapshot_hashes(session.get("answers") or {})}
    if reported.get("draft_saved"):
        graph["draft_saved"] = True
    return graph


def record_steps(folder, app_id, reported):
    """Keep the step graph with its session (Bit 7) without moving state:
    later rounds and resumed visits merge into the same graph."""
    graph = _merge_steps(folder, app_id, reported)
    if not graph:
        return None
    fields = {"steps_json": json.dumps(graph, ensure_ascii=False)[:30000]}
    line = steps_mod.graph_summary(graph)
    if line:
        fields["step"] = line[:200]
    return _update(folder, app_id, **fields)


def reap(folder):
    """Housekeeping, cheap enough for every check: waiting sessions past their
    expiry become expired (answers stay in the bank), and a resume claim whose
    browser vanished frees its session back to waiting. Returns how many
    sessions changed."""
    if not _available(folder):
        return 0
    now = _stamp(_now())
    try:
        with db.transaction(folder) as connection:
            expired = connection.execute(
                "UPDATE fill_sessions SET state = 'expired', claim_token = NULL,"
                " claim_until = NULL, updated_at = ?"
                " WHERE state IN ('ready', 'waiting-login', 'waiting-user')"
                " AND expires_at < ?", (now, now)).rowcount
            login_gates = ",".join(f"'{gate}'" for gate in sorted(LOGIN_GATES))
            freed = connection.execute(
                "UPDATE fill_sessions SET state = CASE WHEN gate_kind IN ("
                + login_gates + ") THEN 'waiting-login' ELSE 'waiting-user' END,"
                " claim_token = NULL, claim_until = NULL, updated_at = ?"
                " WHERE state IN ('filling', 'verifying')"
                " AND claim_until IS NOT NULL AND claim_until < ?",
                (now, now)).rowcount
            # A fill that never claimed (launch refused, browser never
            # picked it up, app died mid-verify) has no lease to lapse:
            # stale by its last update, it parks instead of claiming
            # "filling" for ever. A live lease is never touched.
            stale_before = _stamp(_now() - timedelta(seconds=CLAIM_SECONDS))
            stranded = connection.execute(
                "UPDATE fill_sessions SET state = 'parked', claim_token = NULL,"
                " claim_until = NULL, updated_at = ?,"
                " reason = COALESCE(reason, 'The form was interrupted before"
                " it finished. Open it again to carry on.')"
                " WHERE state IN ('filling', 'verifying')"
                " AND (claim_until IS NULL OR claim_until < ?)"
                " AND updated_at < ?",
                (now, now, stale_before)).rowcount
            return expired + freed + stranded
    except Exception:  # noqa: BLE001
        return 0


def waiting(folder, host=None):
    """Sessions waiting for the candidate, oldest first (one login unblocks a
    portal's forms in the order they parked)."""
    if not _available(folder):
        return []
    reap(folder)
    try:
        with db.reading(folder) as read:
            if host:
                rows = read.execute(
                    "SELECT * FROM fill_sessions WHERE state IN (?, ?) AND host = ?"
                    " ORDER BY created_at, app_id", (*WAITING, host.lower())).fetchall()
            else:
                rows = read.execute(
                    "SELECT * FROM fill_sessions WHERE state IN (?, ?)"
                    " ORDER BY created_at, app_id", WAITING).fetchall()
        return [_row(row) for row in rows]
    except Exception:  # noqa: BLE001
        return []


def resumable(folder):
    """Sessions a reloaded or restored tab may resume (Bit 22): a fill that
    was in flight when the tab crashed, a parked form with boxes still left,
    or a filled form the candidate reloads before submitting. Route stops
    (already applied, closed, email-only) and expired sessions never resume.
    Newest first, bounded, so a page load is offered only live threads."""
    if not _available(folder):
        return []
    reap(folder)
    try:
        with db.reading(folder) as read:
            rows = read.execute(
                "SELECT * FROM fill_sessions WHERE state IN ('filling', 'parked', 'done')"
                " AND expires_at >= ? AND (gate_kind IS NULL OR gate_kind NOT LIKE 'route:%')"
                " ORDER BY updated_at DESC LIMIT 20", (_stamp(_now()),)).fetchall()
        return [_row(row) for row in rows]
    except Exception:  # noqa: BLE001
        return []


def _owner_token(owner):
    """A claim owner (the helper's tab) as an opaque stored token: the same
    tab after a reload or crash reclaims its own fill at once, another tab
    cannot take it while the lease lives. The tab number itself is not kept."""
    if owner is None or str(owner) == "":
        return None
    return "tab:" + hashlib.sha256(str(owner).encode("utf-8")).hexdigest()[:24]


def claim(folder, app_id, owner=None, resume=False):
    """Single-flight resume: exactly one tab/run may resume a session.
    Returns a claim token, or None when another resume holds it (duplicate
    triggers are then harmless no-ops). With ``resume`` a parked, done or
    crashed-in-flight session may be claimed again (Bit 22); the owning tab
    reclaims immediately, any other tab waits for the lease to lapse."""
    if not _available(folder):
        return None
    reap(folder)
    token = _owner_token(owner) or secrets.token_urlsafe(12)
    until = _stamp(_now() + timedelta(seconds=CLAIM_SECONDS))
    allowed = (*WAITING, "filling", "parked", "done") if resume else WAITING
    try:
        with db.transaction(folder) as connection:
            row = _row(connection.execute(
                "SELECT * FROM fill_sessions WHERE app_id = ?", (app_id,)).fetchone())
            if row is None or row["state"] not in allowed:
                return None
            if str(row.get("gate_kind") or "").startswith("route:"):
                return None
            expires = _parse(row.get("expires_at"))
            if expires and expires < _now():
                return None
            held_until = _parse(row.get("claim_until"))
            if (row["state"] == "filling" and row.get("claim_token")
                    and held_until and held_until >= _now()
                    and row["claim_token"] != token):
                return None  # another tab is filling this form right now
            same = row["state"] == "filling" and row.get("claim_token") == token
            changed = connection.execute(
                "UPDATE fill_sessions SET state = 'filling', claim_token = ?,"
                " claim_until = ?, attempts = attempts + ?, updated_at = ?"
                " WHERE app_id = ? AND state = ?"
                " AND (claim_token IS ? OR claim_token = ? OR claim_until IS NULL"
                "      OR claim_until < ?)",
                (token, until, 0 if same else 1, _stamp(_now()), app_id,
                 row["state"], row.get("claim_token"), token,
                 _stamp(_now()))).rowcount
        return token if changed else None
    except Exception:  # noqa: BLE001
        return None


def heartbeat(folder, app_id, owner=None):
    """From the helper watching a gated page: is this session still waiting,
    and for how much longer? Keeps the claim alive while a fill is running,
    but only for the tab that owns it: another tab's heartbeat never extends
    a lease it does not hold (Bit 22)."""
    session = get(folder, app_id)
    if session is None:
        return None
    reap(folder)
    session = get(folder, app_id)
    token = _owner_token(owner)
    claimed_by_other = bool(
        session["state"] in ("filling", "verifying")
        and session.get("claim_token")
        and session["claim_token"] != token)
    # Only the owning tab extends its lease: an ownerless heartbeat
    # (a panel poll, a stale page) must not keep a dead claim alive.
    if session["state"] in ("filling", "verifying") \
            and session.get("claim_token") and token \
            and session["claim_token"] == token:
        _update(folder, app_id,
                claim_until=_stamp(_now() + timedelta(seconds=CLAIM_SECONDS)))
    expires = _parse(session["expires_at"])
    return {"state": session["state"], "gate_kind": session.get("gate_kind"),
            "reason": session.get("reason"),
            "claimed_by_other": claimed_by_other,
            "progress": steps_mod.graph_summary(session.get("steps") or {}),
            "expires_in": max(0, int((expires - _now()).total_seconds())) if expires else 0}


def reconcile(session, page_fields):
    """Resume reconciliation, before writing anything: what the page kept, what
    it wiped, and what is new since the session parked.

    `page_fields` is [{label, value}] as read back from the live page.
    Returns {"kept": [labels the page still holds the prepared answer for],
             "wiped": [labels prepared but now empty on the page],
             "changed": [labels holding something else: the candidate's, left alone],
             "new": [labels with no prepared answer: conditional fields]}.
    Pure and testable; the helper's own read-back does the same on the page."""
    answers = (session or {}).get("answers") or {}
    by_key = {_key(label): (label, str(value)) for label, value in answers.items()}
    kept, wiped, changed, new = [], [], [], []
    for field in page_fields or []:
        label, value = str(field.get("label") or ""), str(field.get("value") or "")
        prepared = by_key.get(_key(label))
        if prepared is None:
            new.append(label)
        elif not value.strip():
            wiped.append(label)
        elif _same(value, prepared[1]):
            kept.append(label)
        else:
            changed.append(label)
    return {"kept": kept, "wiped": wiped, "changed": changed, "new": new}


def _key(label):
    return re.sub(r"[^a-z0-9]+", " ", str(label).lower()).strip()


def _same(now, want):
    fold = lambda s: re.sub(r"[^0-9a-z]+", "", str(s).lower())  # noqa: E731
    if fold(now) == fold(want):
        return True
    digits = lambda s: re.sub(r"\D", "", str(s))  # noqa: E731
    a, b = digits(now), digits(want)
    return len(a) >= 7 and len(b) >= 7 and a[-9:] == b[-9:]
