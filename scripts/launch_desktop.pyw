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

from ja.desktop_launch import main  # noqa: E402

if __name__ == "__main__":
    main()
