"""Candidate run policy: the one-time onboarding decisions that let Rolecraft act unattended."""

import json
import os
from datetime import UTC, datetime
from pathlib import Path

from . import desktop

SUBMISSION_MODES = ("auto", "review")
CONSENT_TEXT = (
    "I authorise Rolecraft to submit applications on my behalf, using only my confirmed "
    "profile, to vacancies that pass every automated check. I can pause or revoke this at "
    "any time with `ja candidate policy --submission review`."
)
DEFAULTS = {"submission": {"mode": "review", "consented_at": None, "consent_text": None}}


def policy_path(folder: Path) -> Path:
    return folder / "policy.json"


def load(folder: Path) -> dict:
    path = policy_path(folder)
    if path.is_symlink():
        raise ValueError("The candidate policy must be a local file.")
    if not path.is_file():
        return json.loads(json.dumps(DEFAULTS))
    data = json.loads(path.read_text("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("The candidate policy is unreadable.")
    submission = data.get("submission", {})
    if not isinstance(submission, dict) or submission.get("mode") not in SUBMISSION_MODES:
        raise ValueError("The candidate policy has an unknown submission mode.")
    if submission["mode"] == "auto":
        # auto without the exact consent it was given under is not consent:
        # a hand-edited or half-written policy must fall back to asking.
        stamp = submission.get("consented_at")
        try:
            moment = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            moment = None
        if submission.get("consent_text") != CONSENT_TEXT or moment is None \
                or moment.tzinfo is None:
            raise ValueError(
                "Automatic submission has no recorded consent. "
                "Show the candidate the consent text and record it again.")
    return data


def save(folder: Path, data: dict) -> None:
    if not isinstance(data, dict):
        raise ValueError("The candidate policy is unreadable.")
    submission = data.get("submission") or {}
    if isinstance(submission, dict) and submission.get("mode") == "auto" \
            and submission.get("consent_text") != CONSENT_TEXT:
        raise ValueError("Automatic submission needs the candidate's recorded consent.")
    path = policy_path(folder)
    previous = os.umask(0o077)
    try:
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", "utf-8")
        desktop.replace(temporary, path)
    finally:
        os.umask(previous)


def set_submission(folder: Path, mode: str, *, consent: bool = False) -> dict:
    if mode not in SUBMISSION_MODES:
        raise ValueError(f"Submission mode must be one of {', '.join(SUBMISSION_MODES)}.")
    if mode == "auto" and consent is not True:  # "false"/1 are not consent
        raise ValueError(
            "Automatic submission needs the candidate's one-time consent. "
            f"Show them this text and rerun with --consent: {CONSENT_TEXT}"
        )
    data = load(folder)
    data["submission"] = {
        "mode": mode,
        "consented_at": datetime.now(UTC).isoformat(timespec="seconds") if mode == "auto" else None,
        "consent_text": CONSENT_TEXT if mode == "auto" else None,
    }
    save(folder, data)
    return data


def auto_submit_enabled(folder: Path) -> bool:
    # load() has already verified the recorded consent text and time.
    return load(folder)["submission"]["mode"] == "auto"
