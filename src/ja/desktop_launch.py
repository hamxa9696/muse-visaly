"""Official desktop launcher: start Visaly once, open it once.

The supported way to start Visaly from a desktop shortcut on Windows
(scripts/launch_desktop.pyw, wired by install.ps1) and Mac/Linux
(`visaly`). It exists because a hand-made local launcher that starts
the server and opens Chrome itself bypasses Visaly's launch record,
so when Chrome's profile chooser popped up nobody could tell who
opened it. This launcher:

1. starts the Visaly server only if it is not already answering;
2. records the launch (time + caller) in the canonical diagnostics
   record, like every other browser launch Visaly makes;
3. opens the dashboard exactly once, in the person's chosen Chrome
   profile via a validated --profile-directory when Chrome and a
   chosen/single profile are known, so no profile chooser appears;
   otherwise it falls back to the system default browser, once.

Untracked local launchers (a copied launch_desktop.pyw, a custom
shortcut) are not supported: they do not record launches and may
open Chrome without naming a profile, which is exactly what makes
Chrome ask the person to pick one.
"""
import socket
import subprocess
import sys
import time
import webbrowser

URL = "http://127.0.0.1:8765"
CALLER = "desktop launcher: open Visaly dashboard"


def _answering(port=8765):
    with socket.socket() as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def _start_server(runner=None):
    detached = ({"creationflags": 0x00000008 | 0x00000200}
                if sys.platform == "win32"
                else {"start_new_session": True})
    (runner or subprocess.Popen)(
        [sys.executable, "-m", "ja.web.app", "--no-browser"],
        close_fds=True, **detached)


def open_dashboard(opener=None, helper=None):
    """Open the dashboard once; return how it was opened."""
    from . import extension_place

    helper = helper or extension_place._helper()
    profiles = helper.chrome_profiles()
    chosen = extension_place.choose_profile(None, profiles)
    chrome = helper.find_chrome()
    if chrome and chosen:
        command = helper.launch_command(
            chrome, chosen["directory"], URL)
        (opener or subprocess.Popen)(command)
        extension_place.record_launch(
            None, CALLER, command[1:], url=URL,
            profile_directory=chosen["directory"],
            profile_name=chosen.get("name"),
            system=helper.system_name())
        return {"opened": True, "profile": chosen, "url": URL}
    (opener or webbrowser.open)(URL)
    extension_place.record_launch(
        None, CALLER, [URL], url=URL, system=helper.system_name())
    return {"opened": True, "profile": None, "url": URL}


def main(answering=None, starter=None, opener=None, helper=None,
         wait_seconds=15):
    """Start the server if needed, then open the dashboard once."""
    answering = answering or _answering
    started = False
    if not answering():
        _start_server(runner=starter)
        started = True
        deadline = time.time() + wait_seconds
        while time.time() < deadline and not answering():
            time.sleep(0.25)
    result = open_dashboard(opener=opener, helper=helper)
    result["started_server"] = started
    return result


if __name__ == "__main__":
    main()
