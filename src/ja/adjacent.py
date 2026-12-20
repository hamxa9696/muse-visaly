"""Adjacent steps (Muse Visaly Bit 15): scheduling, references, onboarding.

What surrounds the application form, under the same rules as the form
itself: the worker prepares and records, the candidate decides. Visaly
never books an interview slot silently (it proposes from the candidate's
own availability rules, in both time zones, and the candidate confirms
the exact slot before anything is booked or submitted), never invents or
contacts a referee (the candidate supplies who is asked and approves the
exact words; the referee's consent is asked about, never assumed), and
never fills or keeps the sensitive heart of onboarding paperwork (bank,
tax and identity numbers, right-to-work declarations, signatures — those
park for the candidate and are never banked, learned or shared).

Assessments are parked, always: aptitude, coding, personality and video
interview questions are the candidate's ability being measured, so Visaly
never answers, sits or rehearses answers to them. It says so plainly and
leaves the test untouched. Offer and contract signatures park the same
way — Visaly never signs.

Availability rules and confirmed choices live only in the candidate's own
data folder (adjacent.json, owner-only). No calendar is read: a slot that
fits the rules may still clash with the candidate's diary, and every
proposal says so rather than pretending to know.
"""

import json
import math
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import desktop
from .portal import input_key

STORE = "adjacent.json"

# --- what kind of page/step is this? -------------------------------------

ASSESSMENT = re.compile(
    r"\b(assessment|test|tests|coding|work sample|case study|exam|quiz|"
    r"aptitude|psychometric|cognitive|numerical reasoning|verbal reasoning|"
    r"logical reasoning|abstract reasoning|situational judgement|situational judgment|"
    r"personality (test|questionnaire|assessment)|coding (challenge|test|assessment|exercise)|"
    r"technical (test|assessment|exercise)|take[- ]home (test|assignment|exercise)|"
    r"case study exercise|work sample test|skills? (test|assessment)|"
    r"online (test|assessment)|assessment (centre|center|test|exercise|question)|"
    r"video interview (question|response)|record (your|a) (video )?(answer|response)|"
    r"one[- ]way interview|hirevue|pymetrics|shl\b|codility|hackerrank|testgorilla|"
    r"wonderlic|mensa workout)\b", re.IGNORECASE)
# A field that is itself a test question, even without the word assessment:
# timed/code/essay-under-exam shapes. Kept narrow so ordinary application
# essays ("Why this role?") never match.
ASSESSMENT_FIELD = re.compile(
    r"\b(write|implement|complete) (a |the )?(function|program|algorithm|code)\b|"
    r"\btime (remaining|left)[: ]|you have \d+ minutes|"
    r"\bwhich (of the following|one) is (correct|true|the odd one)|"
    r"\bnext (number|letter|shape) in the (sequence|series)\b|"
    r"\bstrongly (agree|disagree)\b.*\b(somewhat|slightly)\b", re.IGNORECASE)
SCHEDULING = re.compile(
    r"\b(schedule|book|choose|pick|select|confirm) (your |an? |the )?"
    r"(interview|call|meeting|slot|time)\b|\binterview (scheduling|availability|slot)|"
    r"\byour availability\b|\bavailable (times|slots)\b|calendly|doodle poll|"
    r"\bpropose (a |some )?(time|slot)", re.IGNORECASE)
REFERENCE = re.compile(
    r"\breferee|\b(professional|personal|character|employment) references?\b|"
    r"\breference (request|details|contact|information)\b|"
    r"\bwho can we contact\b.*\breference", re.IGNORECASE)
ONBOARDING = re.compile(
    r"\bonboarding\b|\bnew starter\b|\bemployee (details|record|information)\b|"
    r"\bpayroll (details|information)\b|\bright to work\b|\bstart(er)? pack\b|"
    r"\bpre[- ]employment (checks|forms?)\b", re.IGNORECASE)
OFFER = re.compile(
    r"\b(offer letter|employment contract|contract of employment|"
    r"accept (the|this|your) offer|sign (the|your) (contract|offer))\b",
    re.IGNORECASE)

# Sensitive onboarding fields: candidate-only, never banked/learned/shared.
SENSITIVE_ONBOARDING = re.compile(
    r"\bbank\b|\bsort code\b|\biban\b|\brouting (number|code)\b|\baccount (number|holder)\b|"
    r"\bbuilding society\b|\btax (code|id|number|reference)\b|\bnational insurance\b|"
    r"\bsocial security\b|\bpassport (number|no)\b|\bdriving licen[cs]e (number|no)\b|"
    r"\bnational id\b|\bid (number|document number)\b|\bvisa (number|reference)\b|"
    r"\bshare code\b",
    re.IGNORECASE)
DECLARATION = re.compile(
    r"\bdeclar(e|ation)\b|\bi (agree|confirm|understand|acknowledge|certify|accept)\b|"
    r"\bconsent\b|\bsignature\b|\bsign (below|here|and date)\b|\be-?sign\b|"
    r"\bcriminal\b|\bconvict", re.IGNORECASE)
REFEREE_CONSENT = re.compile(
    r"\b(referee|reference).{0,40}\b(consent|permission|agreed|aware|happy)\b|"
    r"\b(consent|permission).{0,40}\b(referee|reference|contact them)\b|"
    r"\bmay we contact\b|\bcan we contact\b", re.IGNORECASE)
SLOT_CHOICE = re.compile(
    r"\b(choose|pick|select|confirm|book) (a |your |the )?(time|slot|date and time)\b|"
    r"\binterview (time|slot|date)\b|\bavailable (times|slots)\b", re.IGNORECASE)


def classify(text, labels=()):
    """What an adjacent page/step is: assessment / scheduling / reference /
    onboarding / offer / application. Assessment wins over everything —
    a test inside an onboarding pack is still a test."""
    blob = " ".join([str(text or "")] + [str(x or "") for x in labels])
    for kind, pattern in (("assessment", ASSESSMENT), ("offer", OFFER),
                          ("scheduling", SCHEDULING), ("reference", REFERENCE),
                          ("onboarding", ONBOARDING)):
        if pattern.search(blob):
            return kind
    return "application"


def park_reason(field, page_kind=""):
    """Why this adjacent field is the candidate's alone, or '' if Visaly may
    prepare/fill it. The one gate screening.resolve and docforms share."""
    label = str(field.get("label") or "")
    section = str(field.get("section") or "")
    blob = f"{label} {section}"
    if page_kind == "assessment" or ASSESSMENT.search(blob) \
            or ASSESSMENT_FIELD.search(label):
        return ("an assessment: this measures your own ability, so Visaly "
                "never answers it — take the test yourself when you are ready")
    if page_kind == "offer" and DECLARATION.search(blob):
        return ("an offer or contract signature: read it and sign it "
                "yourself — Visaly never signs or accepts for you")
    if page_kind == "onboarding" and re.search(
            r"\bright to work\b|\bproof of (identity|address|eligibility)\b|"
            r"\bdate of birth\b|\bbirth date\b", blob, re.I):
        return ("sensitive onboarding details (identity or right-to-work): "
                "type these yourself — Visaly never fills, keeps or shares them")
    if SENSITIVE_ONBOARDING.search(blob):
        return ("sensitive onboarding details (bank, tax or identity): "
                "type these yourself — Visaly never fills, keeps or "
                "shares them")
    if REFEREE_CONSENT.search(blob):
        return ("your referee's consent: only you can say they agreed to "
                "be contacted — check with them first")
    if page_kind == "scheduling" and SLOT_CHOICE.search(blob):
        return ("choosing the interview time: Visaly proposes slots from "
                "your availability rules, and you confirm the exact one "
                "before anything is booked")
    if page_kind == "onboarding" and field.get("type") == "file":
        return ("an onboarding document upload: choose the file yourself "
                "so the right document goes to your new employer")
    if DECLARATION.search(blob) and page_kind in ("onboarding", "reference"):
        return ("a declaration or consent: read it and answer it yourself "
                "— Visaly never declares or consents for you")
    return ""


def never_bank(label, section=None):
    """Adjacent answers that must never become reusable bank/learning:
    bank/tax/ID, referee consent, assessment anything, signatures."""
    blob = f"{label or ''} {section or ''}"
    return bool(SENSITIVE_ONBOARDING.search(blob) or ASSESSMENT.search(blob)
                or ASSESSMENT_FIELD.search(str(label or ""))
                or REFEREE_CONSENT.search(blob)
                or re.search(r"\bsignature\b|\bsign below\b", blob, re.I))


# --- availability rules + slot proposals ---------------------------------

WEEKDAYS = {"mon": 0, "monday": 0, "tue": 1, "tues": 1, "tuesday": 1,
            "wed": 2, "wednesday": 2, "thu": 3, "thur": 3, "thurs": 3,
            "thursday": 3, "fri": 4, "friday": 4, "sat": 5, "saturday": 5,
            "sun": 6, "sunday": 6}


def _zone(name):
    # UTC must work even where the IANA database is missing (a bare
    # Windows Python has none; tzdata is a Windows dependency, but the
    # default zone must never be the thing that breaks first run).
    if str(name or "UTC") in ("UTC", "Etc/UTC", "GMT", "Etc/GMT"):
        return timezone.utc
    try:
        return ZoneInfo(str(name or "UTC"))
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError(f"Unknown time zone {name!r}: use a name like "
                         "Europe/London or Asia/Karachi.") from None


def validate_preferences(raw):
    """Candidate availability rules, checked once so proposals can trust
    them. Windows are local wall-clock in the candidate's own zone.
    Malformed shapes raise a plain ValueError, never a crash."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError("Availability preferences must be an object.")
    zone = str(raw.get("timezone") or "UTC")
    _zone(zone)
    raw_windows = raw.get("windows") or []
    if not isinstance(raw_windows, list) or len(raw_windows) > 50:
        raise ValueError("Availability windows must be a list.")
    windows = []
    for item in raw_windows:
        if not isinstance(item, dict):
            raise ValueError("Each availability window must be an object.")
        raw_days = item.get("days") or []
        if not isinstance(raw_days, (list, tuple)):
            raise ValueError("Availability days must be a list like [\"Mon\", \"Tue\"].")
        days = []
        for day in raw_days:
            if isinstance(day, bool):
                raise ValueError(f"Unknown day {day!r} in availability windows.")
            if isinstance(day, int) and 0 <= day <= 6:
                days.append(day)  # already-validated stored form
                continue
            key = str(day).strip().lower()
            if key not in WEEKDAYS:
                raise ValueError(f"Unknown day {day!r} in availability windows.")
            days.append(WEEKDAYS[key])
        start, end = str(item.get("start") or ""), str(item.get("end") or "")
        for value in (start, end):
            if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value):
                raise ValueError("Availability times look like 09:30 (24-hour).")
        if end <= start:
            raise ValueError("An availability window must end after it starts.")
        if days:
            windows.append({"days": sorted(set(days)), "start": start, "end": end})
    raw_blackout = raw.get("blackout_dates") or []
    if not isinstance(raw_blackout, (list, tuple)) or len(raw_blackout) > 1000:
        raise ValueError("Unavailable dates must be a list of dates.")
    blackout = []
    for day in raw_blackout:
        try:
            parsed = datetime.strptime(str(day).strip(), "%Y-%m-%d").date()
        except (TypeError, ValueError):
            raise ValueError(
                f"Unavailable date {day!r} is not a date like 2027-01-05.") from None
        blackout.append(parsed.isoformat())  # normalised: 2027-1-5 -> 2027-01-05
    notice = raw.get("min_notice_hours", 12)
    if isinstance(notice, bool) or not isinstance(notice, (int, float)) \
            or not math.isfinite(notice) or not 0 <= notice <= 24 * 365:
        raise ValueError("min_notice_hours must be a number of hours, 0 or more.")
    notes = raw.get("notes")
    return {"timezone": zone, "windows": windows,
            "blackout_dates": sorted(set(blackout)),
            "min_notice_hours": notice,
            "notes": str(notes)[:300] if isinstance(notes, str) else ""}

def _load(folder):
    path = Path(folder) / STORE
    if not path.is_file():
        return {"preferences": validate_preferences({}), "confirmed": []}
    try:
        data = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    try:
        prefs = validate_preferences(data.get("preferences"))
    except ValueError:
        prefs = validate_preferences({})  # corrupt stored rules: safe defaults
    confirmed = data.get("confirmed")
    return {"preferences": prefs,
            "confirmed": [c for c in confirmed if isinstance(c, dict)]
            if isinstance(confirmed, list) else []}


def _save(folder, data):
    path = Path(folder) / STORE
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                         "utf-8")
    temporary.chmod(0o600)
    desktop.replace(temporary, path)


def preferences(folder):
    return _load(folder)["preferences"]


def set_preferences(folder, raw):
    data = _load(folder)
    data["preferences"] = validate_preferences(raw)
    _save(folder, data)
    return {"saved": True, "preferences": data["preferences"],
            "where": "your own data folder only; no calendar is read"}


def _wall_time_problem(moment, zone):
    """'gap'/'ambiguous'/None for a naive wall time in a zone: a time the
    clocks skip (spring forward) or repeat (autumn back) must never be
    proposed silently — the employer and candidate would mean different
    instants by it."""
    offsets = set()
    for fold in (0, 1):
        aware = moment.replace(tzinfo=zone, fold=fold)
        round_trip = aware.astimezone(timezone.utc).astimezone(zone)
        if round_trip.replace(tzinfo=None) != moment:
            return "gap"
        offsets.add(aware.utcoffset())
    return "ambiguous" if len(offsets) > 1 else None


def _parse_slot(slot):
    """One offered slot -> aware datetime. A slot with no zone is refused:
    guessing a zone is how interviews get missed. Malformed or absurd
    slots raise a plain ValueError the caller turns into a refusal."""
    if not isinstance(slot, dict):
        raise ValueError("That slot is not a date and time.")
    raw = slot.get("start") or slot.get("time") or ""
    if not isinstance(raw, str) or len(raw) > 64:
        raise ValueError("That slot is not a date and time.")
    raw = raw.strip()
    zone_name = slot.get("timezone") or slot.get("zone")
    try:
        moment = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"Slot start {raw!r} is not a date and time.") from None
    if moment.tzinfo is None:
        if not zone_name:
            raise ValueError(
                f"Slot {raw!r} has no time zone: Visaly will not guess one.")
        zone = _zone(zone_name)
        problem = _wall_time_problem(moment, zone)
        if problem == "gap":
            raise ValueError(
                f"Slot {raw!r} falls in the hour the clocks skip in "
                f"{zone_name}: that local time never happens, so Visaly "
                "will not propose it.")
        if problem == "ambiguous":
            raise ValueError(
                f"Slot {raw!r} happens twice in {zone_name} when the "
                "clocks go back: Visaly will not guess which one is meant.")
        moment = moment.replace(tzinfo=zone)
    elif zone_name:
        # An offset that disagrees with the named zone at that wall time
        # is the same trap wearing a number.
        zone = _zone(zone_name)
        problem = _wall_time_problem(moment.replace(tzinfo=None), zone)
        if problem:
            raise ValueError(
                f"Slot {raw!r} is {problem} in {zone_name}: Visaly will "
                "not guess which instant is meant.")
    minutes = slot.get("minutes")
    if minutes is None:
        minutes = slot.get("duration_minutes")
    if minutes is None:
        minutes = 60
    if isinstance(minutes, bool) or not isinstance(minutes, (int, float)) \
            or not math.isfinite(minutes) or int(minutes) != minutes \
            or not 1 <= int(minutes) <= 1440:
        raise ValueError(
            f"Slot duration {minutes!r} is not a possible interview length.")
    try:
        moment + timedelta(minutes=int(minutes))
    except OverflowError:
        raise ValueError(f"Slot start {raw!r} is not a possible date.") from None
    return moment, int(minutes)

def propose_slots(folder, slots, *, now=None):
    """Rank offered slots against the candidate's rules. Proposals only:
    nothing is booked, held or submitted, and each proposal names the
    time in the employer's zone and the candidate's, explicitly."""
    prefs = preferences(folder)
    home = _zone(prefs["timezone"])
    if not isinstance(now, datetime):
        now = datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    if not isinstance(slots, (list, tuple)):
        slots = []
    slots = list(slots)[:500]  # a huge list is refused work, not a hang
    earliest = now + timedelta(hours=float(prefs["min_notice_hours"]))
    proposals, refused = [], []
    for index, slot in enumerate(slots):
        slot_id = str(slot.get("id") or f"slot-{index + 1}")[:80] \
            if isinstance(slot, dict) else f"slot-{index + 1}"
        try:
            start, minutes = _parse_slot(slot)
        except ValueError as error:
            refused.append({"id": slot_id, "why": str(error)})
            continue
        try:
            end = start + timedelta(minutes=minutes)
        except OverflowError:
            refused.append({"id": slot_id, "why": "that slot is not a possible date"})
            continue
        if end.utcoffset() != start.utcoffset():
            refused.append({"id": slot_id, "why": "the clocks change during "
                            "this slot, so its length is ambiguous; "
                            "Visaly will not propose it silently"})
            continue
        local_start, local_end = start.astimezone(home), end.astimezone(home)
        shown = {
            "id": slot_id,
            "employer_time": start.strftime("%a %d %b %Y %H:%M %Z"),
            "your_time": local_start.strftime("%a %d %b %Y %H:%M %Z"),
            "minutes": minutes,
            "needs_confirmation": True,
            "calendar_checked": False,
        }
        if slot.get("taken") or slot.get("available") is False:
            refused.append({**shown, "why": "the employer marks this slot taken"})
            continue
        if start < earliest:
            refused.append({**shown, "why": "inside your minimum notice "
                            f"({prefs['min_notice_hours']:g} hours)"})
            continue
        if local_start.strftime("%Y-%m-%d") in prefs["blackout_dates"]:
            refused.append({**shown, "why": "a date you marked unavailable"})
            continue
        fits = any(local_start.weekday() in w["days"]
                   and w["start"] <= local_start.strftime("%H:%M")
                   and local_end.strftime("%H:%M") <= w["end"]
                   and local_start.date() == local_end.date()
                   for w in prefs["windows"])
        if prefs["windows"] and not fits:
            refused.append({**shown, "why": "outside your availability windows"})
            continue
        proposals.append({**shown, "_sort": start.timestamp()})
    proposals.sort(key=lambda item: item["_sort"])
    for item in proposals:
        item.pop("_sort", None)
    return {
        "proposals": proposals, "refused": refused,
        "your_timezone": prefs["timezone"],
        "booked": False,
        "next": ("Nothing is booked. Confirm the exact slot you want and "
                 "Visaly records it; you press the employer's confirm "
                 "button yourself. Visaly has not checked your calendar — "
                 "a proposed slot may still clash with your diary."),
    }


def confirm_slot(folder, slot, *, candidate_confirmed=False):
    """Record the candidate's exact choice. Without their explicit
    confirmation this refuses; even with it, Visaly records and prepares —
    the employer's booking button stays the candidate's press."""
    if not candidate_confirmed:
        return {"recorded": False, "booked": False,
                "why": "Visaly never accepts a slot silently: confirm the "
                       "exact time yourself first."}
    start, minutes = _parse_slot(slot)
    prefs = preferences(folder)
    home = _zone(prefs["timezone"])
    record = {
        "id": str(slot.get("id") or "slot")[:80],
        "employer_time": start.strftime("%a %d %b %Y %H:%M %Z"),
        "your_time": start.astimezone(home).strftime("%a %d %b %Y %H:%M %Z"),
        "minutes": minutes,
        "confirmed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    data = _load(folder)
    data["confirmed"] = [c for c in data["confirmed"] if c.get("id") != record["id"]]
    data["confirmed"].append(record)
    _save(folder, data)
    return {"recorded": True, "booked": False, "slot": record,
            "next": "Recorded in your data folder. Now press the employer's "
                    "confirm/book button for this exact slot yourself — "
                    "if it has just been taken, ask Visaly to propose again."}


# --- references ------------------------------------------------------------

def prepare_reference(candidate, referee, *, company="", role="",
                      words="", consent_confirmed=False):
    """Prepare (never send) a reference request. The referee is supplied
    by the candidate, never invented; their consent is asked about; the
    exact words are the candidate's to approve."""
    referee = referee or {}
    name = str(referee.get("name") or "").strip()
    email = str(referee.get("email") or "").strip()
    if not name or "@" not in email:
        return {"ready": False, "sent": False,
                "why": "Give your referee's name and email yourself — "
                       "Visaly never invents a referee."}
    own_name = input_key((candidate or {}).get("name") or "")
    own_email = str((candidate or {}).get("email") or "").strip().lower()
    if (own_name and input_key(name) == own_name) or \
            (own_email and email.lower() == own_email):
        return {"ready": False, "sent": False,
                "why": "That referee is you: an employer needs someone "
                       "else who has seen your work."}
    if not consent_confirmed:
        return {"ready": False, "sent": False, "needs": "referee-consent",
                "why": "Check with your referee first that they are happy "
                       "to be contacted, then confirm it here. Visaly "
                       "never contacts them for you."}
    draft = words.strip() or (
        f"Dear {name},\n\nThank you for agreeing to act as a referee for me"
        + (f" for the {role} role" if role else "")
        + (f" at {company}" if company else "")
        + ". The employer may contact you at this email address. "
          "Please let me know if anything changes.\n")
    return {"ready": True, "sent": False, "to": email,
            "subject": "Reference request" + (f" — {company}" if company else ""),
            "draft": draft,
            "next": "These exact words are yours to approve and send "
                    "yourself; Visaly has not contacted your referee."}


# --- onboarding plan ---------------------------------------------------------

def onboarding_plan(fields):
    """Disposition onboarding fields before any filling: ordinary profile
    fields may be prepared from the candidate's own facts; sensitive,
    declaration, signature and upload fields park with plain reasons."""
    prepare, parked = [], []
    for field in fields or []:
        reason = park_reason(field, "onboarding")
        if reason:
            parked.append({"label": field.get("label") or "", "why": reason})
        else:
            prepare.append({"label": field.get("label") or "",
                            "from": "your profile and saved answers"})
    return {"prepare": prepare, "parked": parked,
            "note": "Bank, tax and identity details are never filled, "
                    "banked, learned or shared; declarations and "
                    "signatures are yours; uploads are your choice of file."}
