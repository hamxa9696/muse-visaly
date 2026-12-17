"""Portal-triggered extension placement (dashboard button).

The candidate clicks "Add Visaly to Chrome" in Visaly; this stages/builds
the extension, copies its folder path to the clipboard, and opens Chrome
at chrome://extensions. Chrome still requires the person's own clicks
(Developer mode -> Load unpacked -> choose folder -> Allow): normal
Chrome cannot silently install an unpacked extension, and Visaly does
not bypass that. If a Chrome Web Store listing URL is configured
(VISALY_EXTENSION_STORE_URL, or policy.json extension.store_url), the
button instead opens the listing, where "Add to Chrome" is the only
click. No request data reaches a command or a path: every path here is
fixed by the install layout.
"""
import importlib.util
import json
import os
import re
import subprocess
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[2]
STORE_HOSTS = {"chromewebstore.google.com"}
_STORE_PATH = re.compile(r"^/detail/[a-z0-9-]+/[a-z]{32}/?$")


def _helper():
    spec = importlib.util.spec_from_file_location(
        "visaly_place_extension", ROOT / "scripts" / "place_extension.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def store_url(folder=None, environ=None):
    """Configured Web Store listing, validated; anything else is ignored."""
    environ = os.environ if environ is None else environ
    url = environ.get("VISALY_EXTENSION_STORE_URL") or ""
    if not url and folder is not None:
        try:
            data = json.loads((Path(folder) / "policy.json").read_text("utf-8"))
            url = str((data.get("extension") or {}).get("store_url") or "")
        except Exception:
            url = ""
    if not url:
        return None
    parsed = urlparse(url)
    if (parsed.scheme != "https" or parsed.hostname not in STORE_HOSTS
            or parsed.username or parsed.password or parsed.query
            or not _STORE_PATH.match(parsed.path)):
        return None
    return url


def status(folder=None):
    helper = _helper()
    staged = Path.home() / "Visaly-extension"
    hits = helper.installed_in_chrome(staged)
    return {
        "installed": bool(hits),
        "profiles": [hit["profile"] for hit in hits],
        "store_url": store_url(folder),
        "staged_folder": str(staged),
        "chrome_found": bool(helper.find_chrome()),
        "honest_limit": "Chrome cannot silently install an unpacked "
                        "extension; your clicks finish it.",
    }


def place(folder, opener=None):
    """Stage/build, clipboard the folder path, open Chrome. Fixed paths only."""
    helper = _helper()
    url = store_url(folder)
    chrome = helper.find_chrome()
    if url:
        if chrome:
            (opener or subprocess.Popen)([chrome, url])
        return {"mode": "store", "store_url": url, "opened": bool(chrome),
                "steps": ["Click “Add to Chrome”.",
                          "Click “Add extension” when Chrome asks.",
                          "Visaly opens its set-up page: pair, then Allow "
                          "on employer sites."]}
    staged = helper.stage()
    copied = helper.copy_to_clipboard(str(staged))
    opened = False
    if chrome:
        helper.open_extensions_page(chrome, runner=opener)
        opened = True
    pairing = None
    if folder is not None:
        from .web import handoff  # local import: pairing code for the person

        pairing = {"port": handoff.PORT, "code": handoff.token(folder)}

    return {
        "mode": "unpacked", "opened": opened, "chrome_found": bool(chrome),
        "staged_folder": str(staged), "path_copied": copied,
        "pairing": pairing,
        "steps": [
            "In the Chrome page that opened, turn ON “Developer mode” (top right).",
            "Click “Load unpacked”.",
            "Choose the Visaly-extension folder"
            + (" — its path is already copied, just paste it." if copied
               else f" — it is at {staged}."),
            ("Visaly opens its set-up page: paste the pairing code below, "
             "then click “Allow Visaly on employer sites” and Allow."
             if pairing else
             "Come back to Visaly, write your name and email, then click "
             "“Add Visaly to Chrome” again to get the pairing code."),
        ],
        "honest_limit": "Chrome cannot silently install an unpacked "
                        "extension; these clicks are yours, everything "
                        "else is done for you.",
    }
