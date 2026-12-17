"""Visaly desktop launcher (Windows: double-click / desktop shortcut).

Official launcher shipped with Visaly and wired into the desktop
shortcut by install.ps1. Starts the Visaly server once if it is not
already running, records the launch in Visaly's diagnostics, and
opens the dashboard exactly once in your chosen Chrome profile — so
Chrome does not ask you to pick a profile. A hand-made local copy of
a launcher is not supported: it bypasses the launch record.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from ja.desktop_launch import _show_open_failure, main  # noqa: E402

if __name__ == "__main__":
    try:
        result = main()
    except Exception as exc:  # pythonw: nothing may fail silently
        _show_open_failure(
            "Visaly could not start (" + str(exc) + "). "
            "Run the Visaly installer again, then click Visaly.")
        raise SystemExit(1)
    if not (result.get("opened") or result.get("already_open")
            or result.get("server_ready")):
        raise SystemExit(1)
