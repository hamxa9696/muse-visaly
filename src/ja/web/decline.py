"""Declining an application (upstream 48b74a1, adapted to Bit 10's dismiss).

The candidate sets a waiting job aside with a reason (not a fit, the site
blocked Visaly, the job expired...). It leaves the desk and the browser
panel, is never sent or tried again, and can be taken back to exactly where
it was. A job already sent cannot be declined.
"""

import json
import sqlite3

from .. import run
from . import state
from .fresh import DISMISSED

REASONS = {
    "not_fit": "Not a fit for me",
    "blocked": "The job site blocked Visaly",
    "expired": "The job has expired or closed",
    "applied": "I applied another way",
    "terms": "Pay, location or terms don't suit me",
    "other": "Other",
}
PREFIX = f"{DISMISSED}: declined: "


def reasons():
    return [{"code": code, "label": label} for code, label in REASONS.items()]


def decline(app_id, reason, note=""):
    """Set one application aside with its reason. ValueError for an unknown
    application/reason or one already sent."""
    if reason not in REASONS:
        raise ValueError("Pick a reason for declining.")
    note = " ".join(str(note or "").split())[:300]
    with state.db() as connection:
        row = connection.execute("SELECT park_reason FROM applications WHERE id = ?",
                                 (app_id,)).fetchone()
        if row is None:
            raise ValueError("Unknown application.")
        try:
            sent = connection.execute(
                "SELECT 1 FROM application_outcomes WHERE application_id = ? LIMIT 1",
                (app_id,)).fetchone()
        except sqlite3.OperationalError:
            sent = None
        if sent:
            raise ValueError("This application is already sent, so it cannot be declined.")
        was = row["park_reason"] or ""
        if was.startswith(PREFIX):  # declined already: the reason is updated
            was = json.loads(_last(connection, app_id) or "{}").get("was", "")
        said = REASONS[reason] + (f" ({note})" if note else "")
        connection.execute("UPDATE applications SET park_reason = ? WHERE id = ?",
                           (PREFIX + said, app_id))
        run.event(connection, "declined", app_id,
                  json.dumps({"reason": reason, "note": note, "was": was}))
    return {"app_id": app_id, "reason": reason, "said": said}


def take_back(app_id):
    """Undo a decline: the application is back exactly where it was."""
    with state.db() as connection:
        row = connection.execute("SELECT park_reason FROM applications WHERE id = ?",
                                 (app_id,)).fetchone()
        if row is None or not (row["park_reason"] or "").startswith(PREFIX):
            raise ValueError("This application was not declined.")
        was = json.loads(_last(connection, app_id) or "{}").get("was") or None
        connection.execute("UPDATE applications SET park_reason = ? WHERE id = ?",
                           (was, app_id))
        run.event(connection, "decline_undone", app_id, None)
    return {"app_id": app_id}


def declined(connection):
    """The applications the candidate declined, by id."""
    try:
        return {row["id"] for row in connection.execute(
            "SELECT id FROM applications WHERE park_reason LIKE ?", (PREFIX + "%",))}
    except sqlite3.OperationalError:  # no applications yet
        return set()


def _last(connection, app_id):
    row = connection.execute(
        "SELECT detail FROM run_events WHERE kind = 'declined' AND ref = ? "
        "ORDER BY id DESC LIMIT 1", (app_id,)).fetchone()
    return row and row["detail"]
