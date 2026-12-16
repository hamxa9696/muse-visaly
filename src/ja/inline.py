"""Answering parked questions inline, and editing AI answers (Bit 10).

One path for every surface where the candidate types an answer — the desk
card, the queue card, an AI answer they want to correct:

- the answer is the candidate's, provenance ``candidate``, and it wins over
  whatever the AI or the worker had there before;
- it is banked for future forms only when that is safe
  (``screening.bankable``: never diversity/personal, legal or other-person
  answers — those stay with this one application);
- it is merged into this application's prepared answers and its fill
  session, and taken off the parked list, so an open form's later rounds
  fill it in live and a resumed form never re-asks it;
- clearing an answer withdraws it and parks the question again honestly,
  rather than leaving the old value standing;
- doing the same thing twice changes nothing the second time (idempotent),
  and answering never claims the fill itself — resume stays single-flight
  through the Bit 1 claim in the helper path.
"""

import json
from datetime import UTC, datetime

from . import (desktop, fillsession, screening, status as status_mod,
               structure, trustcheck, understand)


def _record_path(folder, app_id):
    return folder / "applications" / str(app_id) / "answers.json"


def _load_record(folder, app_id):
    try:
        record = json.loads(_record_path(folder, app_id).read_text("utf-8"))
        return record if isinstance(record, dict) else {}
    except (OSError, ValueError):
        return {}


def answer(folder, app_id, answers):
    """Apply the candidate's inline answers {label: value}. Returns
    {saved: [{label, banked, reason}], status: the one truthful status}."""
    answers = {str(label).strip(): str(value)
               for label, value in (answers or {}).items() if str(label).strip()}
    record = _load_record(folder, app_id)
    prepared = dict(record.get("answers") or {})
    sources = dict(record.get("sources") or {})
    session = fillsession.get(folder, app_id)
    session_answers = dict((session or {}).get("answers") or {})
    parked = [dict(item) if isinstance(item, dict)
              else {"label": str(item), "reason": ""}
              for item in (session or {}).get("parked") or []]
    saved = []
    for label, value in answers.items():
        value = " ".join(value.split())
        if not value:  # cleared: withdraw and re-park honestly
            prepared.pop(label, None)
            sources.pop(label, None)
            session_answers.pop(label, None)
            if not any(item["label"] == label for item in parked):
                parked.append({"label": label,
                               "reason": "only you know this: it is not in "
                                         "your profile or documents"})
            saved.append({"label": label, "banked": False,
                          "reason": "cleared: the question is left for you again"})
            continue
        allowed, why = screening.bankable(label)
        banked = False
        if allowed:
            banked = bool(screening.remember(folder, label, value).get("saved"))
            why = "" if banked else "kept for this application only"
        learned = None
        if allowed:
            # Active learning (Bit 16): a parked wording the worker was
            # unsure about becomes a structure lesson once the candidate
            # answers it, so it never parks for the same reason again.
            proposal = understand.propose(label, {"type": "text"})
            if proposal and structure.confirm_question(
                    folder, label, proposal["category"],
                    host=(session or {}).get("host", "")):
                learned = proposal["category"]
        prepared[label] = value
        sources[label] = "candidate"  # the candidate's edit wins over the AI's
        # Bit 18: their edit is no longer a best guess, and it is
        # timestamped so the trust check can flag it changed-since-review
        record["best_guesses"] = [x for x in record.get("best_guesses") or []
                                  if x != label]
        record.setdefault("trust_edits", []).append(
            {"label": label, "by": "candidate",
             "at": datetime.now(UTC).isoformat()})
        record["trust_edits"] = record["trust_edits"][-100:]
        session_answers[label] = value
        parked = [item for item in parked if item["label"] != label]
        saved.append({"label": label, "banked": banked, "reason": why,
                          "learned": learned})
    record["answers"] = prepared
    record["sources"] = sources
    record["unknown"] = sorted(set(record.get("unknown") or [])
                               - {item["label"] for item in saved
                                  if prepared.get(item["label"])})
    path = _record_path(folder, app_id)
    if path.parent.is_dir():
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(record, ensure_ascii=False, indent=1),
                             "utf-8")
        temporary.chmod(0o600)
        desktop.replace(temporary, path)
    if session is not None:
        fillsession.merge_answers(folder, app_id, session_answers, parked)
        session = fillsession.get(folder, app_id)
    ai = {label: source for label, source in sources.items()
          if label in prepared}
    trust = trustcheck.from_record(record, session, app_id=app_id)
    return {"saved": saved, "trust": trust,
            "status": status_mod.derive(session, parked=parked, ai=ai,
                                        trust=trust)}
