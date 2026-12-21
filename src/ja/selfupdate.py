"""Safe self-update from the muse-visaly repository (Bit 67).

The desktop app checks the one allowed origin (the private
hamxa9696/muse-visaly repo, through the person's own git sign-in) on
launch and periodically while running. Modes, chosen in Settings:

- "notify" (default): check and show "Update available" with a
  one-click Update now button. Nothing is applied silently.
- "auto": opt-in; an available fast-forward update is applied on
  launch, before the server starts.
- "off": never check.

Safety contract, in order, before anything changes:
1. The install must be a git checkout of branch main whose origin
   is exactly the allowed repository. Any other origin, branch or
   detached HEAD refuses — no arbitrary code source, ever.
2. The working tree must be clean. Local changes are never
   overwritten, stashed or discarded; the update waits and says why.
3. Only a fast-forward is applied (local commit is an ancestor of
   the remote). A diverged history refuses.
4. Candidate databases are backed up (SQLite backup API, checksum
   recorded) before the merge; candidate data lives outside the
   repo and is never touched by the merge itself.
5. After the merge the installer refresh runs (package reinstall,
   stale own server restarted, identity proof of the new build,
   extension folder restaged). Any failure rolls the checkout back
   to the exact previous commit and refreshes again.
6. Git hooks from the checkout never run (hooks path pointed at an
   empty folder) and git never prompts: offline or signed-out git
   becomes a plain message, not a hang.

There is no publisher signing yet (docs/RELEASE.md): trust comes
from the person's own git credentials to the private repo plus the
fast-forward/origin checks above. That limit is stated, not hidden.
"""
import contextlib
import hashlib
import json
import logging
import os
import re
import sqlite3
import subprocess
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

from . import desktop

log = logging.getLogger(__name__)

ALLOWED_ORIGINS = {
    "https://github.com/hamxa9696/muse-visaly",
    "https://github.com/hamxa9696/muse-visaly.git",
    "git@github.com:hamxa9696/muse-visaly.git",
    "ssh://git@github.com/hamxa9696/muse-visaly.git",
}
MODES = ("notify", "auto", "off")
CHECK_EVERY_SECONDS = 6 * 3600
STATE_NAME = "update-state.json"
_SHA = re.compile(r"^[0-9a-f]{40}$")


def repo_root():
    return Path(__file__).resolve().parents[2]


def state_dir():
    from . import db
    return db.data_root()


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _state_path(folder=None):
    return Path(folder or state_dir()) / STATE_NAME


def load_state(folder=None):
    path = _state_path(folder)
    try:
        data = json.loads(path.read_text("utf-8"))
        if isinstance(data, dict):
            return data
    except Exception as error:  # noqa: BLE001 - corrupt state reads empty
        log.warning("update state unreadable, starting empty: %s", error)
    return {}


def save_state(state, folder=None):
    path = _state_path(folder)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n",
                         "utf-8")
    desktop.replace(temporary, path)
    return state


def mode(folder=None):
    chosen = load_state(folder).get("mode")
    return chosen if chosen in MODES else "notify"


def set_mode(chosen, folder=None):
    if chosen not in MODES:
        raise ValueError("Update mode must be notify, auto or off.")
    state = load_state(folder)
    state["mode"] = chosen
    return save_state(state, folder)


def _git(root, args, runner=None, timeout=30):
    """One git command, list form, no shell, no hooks, no prompts."""
    hooks = Path(root) / ".visaly-no-hooks"
    command = ["git", "-C", str(root),
               "-c", f"core.hooksPath={hooks}",
               "-c", "protocol.ext.allow=never"] + list(args)
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    try:
        done = (runner or subprocess.run)(
            command, capture_output=True, text=True,
            timeout=timeout, env=env)
    except (OSError, subprocess.TimeoutExpired) as error:
        return 1, "", str(error)
    return done.returncode, (done.stdout or "").strip(), \
        (done.stderr or "").strip()


def _build_of(root):
    try:
        return str(json.loads((Path(root) / "extension" / "build.json")
                              .read_text("utf-8")).get("build") or "")
    except Exception:
        return ""


def _plain_git_failure(stderr):
    text = (stderr or "").lower()
    if any(word in text for word in
           ("could not resolve host", "network is unreachable",
            "connection timed out", "failed to connect",
            "temporary failure")):
        return ("Visaly could not reach GitHub to check for updates. "
                "You may be offline; nothing was changed.")
    if any(word in text for word in
           ("authentication failed", "permission denied",
            "repository not found", "could not read username")):
        return ("GitHub would not let this computer read the Visaly "
                "repository. Sign in to GitHub in git on this "
                "computer, then check again. Nothing was changed.")
    return ("Visaly could not check for updates just now. "
            "Nothing was changed.")


def check(root=None, folder=None, runner=None, fetch=True):
    """Check the allowed origin for a newer main. Records the result
    in the update state and returns it. Never changes the checkout
    (fetch only updates git's remote-tracking records)."""
    root = Path(root) if root else repo_root()
    state = load_state(folder)
    result = {"mode": mode(folder), "checked_at": _now(),
              "current_commit": "", "current_build": _build_of(root),
              "remote_commit": "", "remote_build": "",
              "behind": 0, "available": False, "can_apply": False,
              "state": "unknown", "message": ""}
    code, head, _ = _git(root, ["rev-parse", "HEAD"], runner)
    if code != 0 or not _SHA.match(head):
        result.update(state="not-a-checkout", message=(
            "This Visaly was not installed from git, so it cannot "
            "update itself. Install from the repository once, then "
            "updates work here."))
        return _record(state, result, folder)
    result["current_commit"] = head
    code, branch, _ = _git(root, ["branch", "--show-current"], runner)
    code_o, origin, _ = _git(root, ["remote", "get-url", "origin"], runner)
    if code_o != 0 or origin not in ALLOWED_ORIGINS:
        result.update(state="wrong-origin", message=(
            "This copy does not come from the Visaly repository "
            "Visaly updates from, so it will not update itself."))
        return _record(state, result, folder)
    if branch != "main":
        result.update(state="wrong-branch", message=(
            f"This copy is on branch {branch or '(none)'}, not main, "
            "so Visaly will not update it automatically."))
        return _record(state, result, folder)
    if fetch:
        code, _out, err = _git(
            root, ["fetch", "--no-tags", "origin", "main"],
            runner, timeout=60)
        if code != 0:
            result.update(state="unreachable",
                          message=_plain_git_failure(err))
            return _record(state, result, folder)
    code, remote, _ = _git(root, ["rev-parse", "FETCH_HEAD"], runner)
    if code != 0 or not _SHA.match(remote):
        result.update(state="unreachable", message=(
            "Visaly could not read the latest version from GitHub. "
            "Nothing was changed."))
        return _record(state, result, folder)
    result["remote_commit"] = remote
    code, shown, _ = _git(
        root, ["show", "FETCH_HEAD:extension/build.json"], runner)
    if code == 0:
        try:
            result["remote_build"] = str(
                json.loads(shown).get("build") or "")
        except Exception as error:  # noqa: BLE001 - build name is a label
            log.warning("remote build unreadable: %s", error)
    if remote == head:
        result.update(state="current", message=(
            f"Visaly is up to date ({result['current_build'] or 'current build'})."))
        return _record(state, result, folder)
    code, _o, _e = _git(
        root, ["merge-base", "--is-ancestor", head, remote], runner)
    if code != 0:
        result.update(state="diverged", message=(
            "This copy and the repository have both changed, so "
            "Visaly will not update it automatically. Your copy "
            "and your data are untouched."))
        return _record(state, result, folder)
    code, count, _ = _git(
        root, ["rev-list", "--count", f"{head}..{remote}"], runner)
    result["behind"] = int(count) if code == 0 and count.isdigit() else 0
    code, dirty, _ = _git(root, ["status", "--porcelain"], runner)
    result["available"] = True
    if dirty:
        result.update(state="local-changes", message=(
            "An update is available, but this copy has local "
            "changes. Visaly never overwrites local changes, so "
            "the update is waiting."))
        return _record(state, result, folder)
    result.update(state="available", can_apply=True, message=(
        f"Update available: {result['remote_build'] or remote[:7]}"
        + (f" ({result['behind']} change"
           f"{'s' if result['behind'] != 1 else ''})"
           if result["behind"] else "") + "."))
    return _record(state, result, folder)


def _record(state, result, folder):
    state.update({key: result[key] for key in
                  ("checked_at", "current_commit", "current_build",
                   "remote_commit", "remote_build", "behind",
                   "available", "can_apply", "state", "message")})
    state.setdefault("mode", "notify")
    save_state(state, folder)
    return {**result, "mode": state["mode"],
            "last_result": state.get("last_result")}


def status(folder=None, root=None, check_if_stale=False, runner=None):
    """Recorded update status; optionally refresh when the last
    check is older than CHECK_EVERY_SECONDS (periodic check while
    the app runs). Auto mode never applies from a status read —
    applying happens on launch or by the person's click, never
    under running work."""
    state = load_state(folder)
    if mode(folder) == "off":
        return {"mode": "off", "state": "off", "available": False,
                "can_apply": False,
                "current_build": _build_of(root or repo_root()),
                "message": "Update checks are off."}
    stale = True
    try:
        checked = datetime.fromisoformat(state["checked_at"])
        stale = (datetime.now(timezone.utc) - checked).total_seconds() \
            >= CHECK_EVERY_SECONDS
    except Exception:
        stale = True
    if check_if_stale and stale and not state.get("applying"):
        thread = threading.Thread(
            target=lambda: _quiet_check(root, folder, runner),
            daemon=True)
        thread.start()
    return {"mode": mode(folder),
            "state": state.get("state", "unknown"),
            "available": bool(state.get("available")),
            "can_apply": bool(state.get("can_apply")),
            "current_commit": state.get("current_commit", ""),
            "current_build": state.get("current_build")
            or _build_of(root or repo_root()),
            "remote_commit": state.get("remote_commit", ""),
            "remote_build": state.get("remote_build", ""),
            "behind": state.get("behind", 0),
            "checked_at": state.get("checked_at"),
            "applying": bool(state.get("applying")),
            "last_result": state.get("last_result"),
            "message": state.get("message", "")}


def _record_check_failure(folder, error, when):
    """Bit 84: a failed update check is recorded where the
    Updates screen reads it, never silently swallowed. If the
    state file itself is unwritable there is nothing left to
    record in, and opening Visaly must not block on it."""
    with contextlib.suppress(Exception):
        state = load_state(folder)
        state.update(
            state="check-failed", checked_at=_now(),
            message=(f"Visaly could not check for updates {when} "
                     f"({error}). Nothing was changed."))
        save_state(state, folder)


def _quiet_check(root, folder, runner):
    try:
        check(root=root, folder=folder, runner=runner)
    except Exception as error:
        _record_check_failure(folder, error, "just now")


def _backup_databases(folder):
    """SQLite-backup every candidate profile.db under the data root.
    Returns (backup_dir, [records]). Candidate data is outside the
    repo; this is belt-and-braces before code that may migrate it."""
    base = Path(folder or state_dir())
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    target = base / "update-backups" / stamp
    records = []
    candidates = base / "candidates"
    if candidates.is_dir():
        for profile in sorted(candidates.glob("*/profile.db")):
            if profile.is_symlink():
                continue
            out = target / profile.parent.name / "profile.db"
            out.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            source = sqlite3.connect(
                f"file:{profile.resolve().as_posix()}?mode=ro", uri=True)
            try:
                dest = sqlite3.connect(out)
                try:
                    source.backup(dest)
                finally:
                    dest.close()
            finally:
                source.close()
            os.chmod(out, 0o600)
            digest = hashlib.sha256(out.read_bytes()).hexdigest()
            records.append({"candidate": profile.parent.name,
                            "file": str(out), "sha256": digest})
    if records:
        (target / "record.json").write_text(
            json.dumps({"at": _now(), "databases": records}, indent=2),
            "utf-8")
    return (str(target) if records else None), records


def _refresh(root, runner=None):
    """Installer refresh after a merge (or rollback): reinstall the
    package into the existing venv when there is one, restart a
    stale own server with identity proof, restage the extension.
    Returns (ok, plain message)."""
    root = Path(root)
    venv_python = root / ".venv" / (
        "Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    if venv_python.is_file():
        command = [str(venv_python), "-m", "pip", "install", "--quiet",
                   "-e", f"{root}[render,web]"]
        try:
            done = (runner or subprocess.run)(
                command, capture_output=True, text=True, timeout=600)
        except (OSError, subprocess.TimeoutExpired) as error:
            return False, f"Installing the update failed ({error})."
        if done.returncode != 0:
            return False, "Installing the update failed."
    native_note = ""
    if sys.platform == "darwin":
        app = Path.home() / "Applications" / "Visaly.app"
        if app.is_dir():
            python = venv_python if venv_python.is_file() \
                else Path(sys.executable)
            try:
                built = (runner or subprocess.run)(
                    [str(python), "-m", "ja.desktop_app", "build-mac",
                     "--app", str(app), "--repo", str(root),
                     "--python", str(python)],
                    capture_output=True, text=True, timeout=300,
                    env={**os.environ,
                         "PYTHONPATH": str(root / "src")})
                if getattr(built, "returncode", 1) == 3:
                    detail = ""
                    for line in (getattr(built, "stdout", "")
                                 or "").splitlines():
                        if "NOT BUILT" in line:
                            detail = line.strip()[:300]
                            break
                    native_note = (" The native Mac window was not "
                                   "rebuilt, so Visaly.app opens in "
                                   "a browser window for now."
                                   + (f" {detail}" if detail else ""))
                elif getattr(built, "returncode", 1) != 0:
                    native_note = (" Visaly.app could not be "
                                   "rebuilt; run install.sh again.")
            except (OSError, subprocess.TimeoutExpired):
                native_note = (" Visaly.app could not be rebuilt; "
                               "run install.sh again.")
    try:
        from . import desktop_launch
        code = desktop_launch.refresh_server()
    except Exception as error:
        return False, f"The updated Visaly could not be proven ({error})."
    if code != 0:
        return False, ("The updated Visaly did not prove itself. "
                       "Close Visaly completely, then open it again.")
    extension_note = ""
    try:
        from . import extension_place
        extension_place.prepare_folder()
    except Exception as error:
        # Guide restages on demand, but the failure is named, not
        # swallowed (bit 84).
        extension_note = (f" The extension folder could not be "
                          f"restaged yet ({error}); the set-up guide "
                          "will prepare it when you open it.")
    return True, ("Updated Visaly is answering and proved "
                  "its build." + native_note + extension_note)


def apply(root=None, folder=None, runner=None, refresh=None):
    """Apply an available fast-forward update, or roll back trying.
    Returns the recorded result dict. Never touches candidate data
    beyond the pre-update database backup."""
    root = Path(root) if root else repo_root()
    state = load_state(folder)
    if state.get("applying"):
        return {"ok": False, "state": "applying",
                "message": "An update is already being applied."}
    found = check(root=root, folder=folder, runner=runner)
    if not found.get("can_apply"):
        return {"ok": False, "state": found["state"],
                "message": found["message"]}
    previous, target = found["current_commit"], found["remote_commit"]
    state = load_state(folder)
    state["applying"] = True
    save_state(state, folder)
    try:
        backup_dir, _records = _backup_databases(folder)
        code, _out, err = _git(
            root, ["merge", "--ff-only", target], runner, timeout=120)
        if code != 0:
            raise RuntimeError(
                "The update could not be applied cleanly. "
                "Nothing was changed.")
        ok, message = (refresh or _refresh)(root, runner=runner) \
            if refresh else _refresh(root, runner=runner)
        if not ok:
            raise RuntimeError(message)
        result = {"ok": True, "state": "updated", "at": _now(),
                  "from_commit": previous, "to_commit": target,
                  "build": _build_of(root), "backup": backup_dir,
                  "message": (
                      f"Visaly updated to {_build_of(root) or target[:7]}. "
                      "Reload the extension in Chrome "
                      "(Manage extensions, reload arrow) so its pill "
                      "shows the new build. Your data was backed up "
                      "first and is untouched.")}
    except Exception as error:
        # Roll back only the exact merge we just made, from a tree
        # that was verified clean before it.
        code, head, _ = _git(root, ["rev-parse", "HEAD"], runner)
        rolled = False
        if code == 0 and head == target:
            code, _o, _e = _git(
                root, ["reset", "--hard", previous], runner, timeout=120)
            rolled = code == 0
            if rolled:
                try:
                    (refresh or _refresh)(root, runner=runner) \
                        if refresh else _refresh(root, runner=runner)
                except Exception as error:  # noqa: BLE001 - rollback stands
                    log.warning("refresh after rollback failed: %s", error)
        result = {"ok": False, "state": "rolled-back" if rolled
                  else "failed", "at": _now(),
                  "from_commit": previous, "to_commit": target,
                  "message": (
                      f"{error} "
                      + ("Visaly was put back exactly as it was; "
                         "your data is untouched."
                         if rolled else
                         "Your data is untouched; close Visaly and "
                         "open it again, then check for updates."))}
    state = load_state(folder)
    state["applying"] = False
    state["last_result"] = result
    if result["ok"]:
        state.update(state="current", available=False, can_apply=False,
                     current_commit=target,
                     current_build=result["build"],
                     message=result["message"])
    save_state(state, folder)
    return result


def maybe_update_on_launch(root=None, folder=None, runner=None,
                           refresh=None):
    """Launch hook: check (bounded, offline-safe); apply only when
    the person opted into automatic updates. Returns the check or
    apply result, or None when checks are off. Never raises: a
    failed check must not stop Visaly opening."""
    try:
        if mode(folder) == "off":
            return None
        found = check(root=root, folder=folder, runner=runner)
        if mode(folder) == "auto" and found.get("can_apply"):
            return apply(root=root, folder=folder, runner=runner,
                         refresh=refresh)
        return found
    except Exception as error:
        _record_check_failure(folder, error, "on open")
        return None


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    command = args[0] if args else "status"
    if command == "check":
        result = check()
    elif command == "apply":
        result = apply()
    elif command == "status":
        result = status(check_if_stale=False)
    elif command == "mode" and len(args) == 2:
        try:
            set_mode(args[1])
        except ValueError as error:
            print(str(error), file=sys.stderr)
            return 2
        result = status()
    else:
        print("Usage: python -m ja.selfupdate "
              "[status|check|apply|mode notify|auto|off]",
              file=sys.stderr)
        return 2
    print(result.get("message") or result.get("state") or "Done.")
    if result.get("current_build"):
        print(f"Current build: {result['current_build']}")
    if result.get("remote_build"):
        print(f"Latest build: {result['remote_build']}")
    return 0 if result.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
