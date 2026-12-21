"""Handing an application form to the candidate already filled in, in an ordinary browser.

Some employers' forms check for robots when Submit is pressed and turn away any window that a
program is driving. Visaly never tries to pass such a check, and never hides what a window is.
So for these forms it does not drive a browser at all. The form opens in a plain browser that
carries one small helper, an extension Visaly writes. When the employer's page has loaded,
the helper asks Visaly on this Mac whether that page is a form Visaly just opened; if it is,
it has fill.js write the answers in and attach the CV, and reports what was filled. No
program is connected to the window. The candidate reads the form and presses Submit, and any
check the employer runs then meets a person. The helper never presses Submit. Nothing is
switched on to make a browser look like something else.

Visaly's browser is the one browser the candidate uses with Visaly: every form, posting and
sign-in opens there. It has one lasting profile (`browser/visaly-browser`), so a sign-in the
candidate makes there is kept for the next form on that site. Automatic sending does not use
it: that runs unseen, in a browser of its own, and never where a robot check waits.

The helper is a loader that only relays, plus agent.js and fill.js, which do the work and
which the browser reads from disk every time a page loads. That matters: a browser keeps its
copy of a helper's loader while it runs, and a helper cannot safely reload itself (it stays
dead until the browser restarts), so anything that may change must not live in the loader.
Should the loader itself change (a Visaly update), a running window is asked to be closed
once; it starts again with the new loader and the same profile, sign-ins kept.
"""

import base64
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from .. import desktop, fillsession, forms, formtypes, gettoform, hosts, naming, run, screening, tracking
from ..applylinks import eures_how, resolve
from . import state

SCRIPT = Path(__file__).parent / "fill.js"
AGENT = Path(__file__).parent / "agent.js"
MAX_FILE = 900_000  # bytes; a larger CV is attached by hand
APP_ID = re.compile(r"APP-[0-9a-f]{6,40}")
PORT = 8765  # the dashboard's own port; app.py sets it
WAIT = 150  # seconds for the page to load and the helper to fill it
FOLDERS = {"window": "helper"}  # generated helper home: Visaly's browser
HOMES = {"window", "extension"}  # + the packaged extension in the candidate's own browser (Bit 29)
# Pairing handshake (Bit 48): the app and the packaged extension carry the
# same build stamp, so a stale staged extension folder (or an old app still
# running after an update) is named plainly instead of failing as a generic
# "something went wrong". Bump both together: here, extension/service-worker.js,
# extension/build.py and extension/manifest.json.
EXTENSION_BUILD = "bit86-1"
PAIRING_PROTOCOL = 2
QUIET = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}

LOADER = """// Written by Visaly (handoff.py). A relay and nothing more, so that it never needs
// changing: a browser keeps its copy of this file. When a page has loaded it puts fill.js
// and agent.js into it (read from disk each time); they do the work and reach Visaly on this
// Mac only through here. Nothing in the helper presses Submit. The Visaly panel beside the
// page (panel.html and panel.js, also read from disk) reaches Visaly the same way.
const BASE = "http://127.0.0.1:__PORT__/api/filler", TOKEN = "__TOKEN__", HOME = "__HOME__", BUILD = "__BUILD__";
const mark = (path) => path + (path.includes("?") ? "&" : "?") + "home=" + HOME + "&build=" + BUILD;
const call = (path, more) => fetch(BASE + mark(path), Object.assign({}, more, {
  headers: Object.assign({"X-Visaly": TOKEN}, more && more.headers)}));
// which tab belongs to which application, so a form the posting leads to is filled too
const claims = async (change) => {
  const kept = (await chrome.storage.session.get("claims")).claims || {};
  if (change) { change(kept); await chrome.storage.session.set({claims: kept}); }
  return kept;
};
const place = (tabId, url) => {
  if (!/^https?:/.test(url || "")) return;
  chrome.scripting.executeScript({target: {tabId}, files: ["fill.js", "agent.js"]}).catch(() => {});
};
chrome.tabs.onUpdated.addListener((tabId, change, tab) => {
  // a full load, and an in-page (SPA) route change, which never reaches
  // "complete" again: the agent in the page is idempotent, so putting it
  // there again only wakes it to look at the new route (Bit 22)
  if (change.status === "complete" || change.url) place(tabId, change.url || tab.url);
});
chrome.tabs.onCreated.addListener(async (tab) => {  // a form the posting opens in a new tab
  const from = tab.openerTabId !== undefined && (await claims())[tab.openerTabId];
  if (from) await claims((kept) => { kept[tab.id] = from; });
});
chrome.tabs.onRemoved.addListener(async (tabId) => {
  if ((await claims())[tabId]) await claims((kept) => { delete kept[tabId]; });
});
chrome.runtime.onMessage.addListener((message, sender, respond) => {
  const tab = sender.tab && sender.tab.id;
  // Allowlist (Bit 27): the relay carries the helper's pass, so it must never
  // be usable as a general bridge to Visaly's API (no "/../settings/...").
  const allowed = /^[/](pending|panel|done|hello|sent|typed|seen|trace|survival)([/?]|$)/.test(message.path || "")
    || /^[/](pending|session|answer|guide|choose|operate|operated|open|decline)[/]APP-[0-9a-f]{6,40}([/?]|$)/.test(message.path || "");
  if (message.op === "call" && sender.id === chrome.runtime.id && allowed) {
    const more = message.body === undefined ? {} : {method: "POST", body: JSON.stringify(message.body),
                                                    headers: {"Content-Type": "application/json"}};
    call(message.path, more)
      .then(async (reply) => respond({status: reply.status, json: await reply.json().catch(() => null)}))
      .catch(() => respond(null));  // Visaly is not running
    return true;
  }
  if (message.op === "panel" && sender.tab) {  // the candidate pressed Show Visaly
    chrome.sidePanel.open({windowId: sender.tab.windowId})
      .then(() => respond(true)).catch(() => respond(false));
    return true;
  }
  if (message.op === "claim" && tab !== undefined) {
    claims(message.app ? (kept) => { kept[tab] = message.app; } : null)
      .then((kept) => respond({app: kept[tab] || null, tab: tab}));
    return true;
  }
  return false;
});
// the toolbar's Visaly button opens the panel too
chrome.sidePanel.setPanelBehavior({openPanelOnActionClick: true}).catch(() => {});
const hello = () => call("/hello", {method: "POST"}).catch(() => {});
chrome.runtime.onInstalled.addListener(hello);
chrome.runtime.onStartup.addListener(hello);
chrome.tabs.query({}, (tabs) => tabs.forEach((tab) => tab.status === "complete" && place(tab.id, tab.url)));
"""

# What an employer's page says once an application has arrived. Narrower than the walker's
# list: "thank you for your interest" also stands in many adverts.
RECEIPTS = [
    r"thank(?:s| you) for (?:applying|your application)|"
    r"application (?:has been |was )?(?:successfully )?(?:submitted|sent)|"
    # Workable's own words: "Your application for the ... job was submitted successfully"
    r"application\b[^.!?\n]{0,80}\b(?:was|has been) (?:successfully )?(?:submitted|sent|received)|"
    r"we(?:['’]ve| have)? received your application|application (?:has been )?received",
    forms.MORE_RECEIPTS.pattern,
]
REMEMBER = 86_400  # seconds a filled form is watched for the employer's confirmation

_slots, _lock = {}, threading.Lock()  # app -> the form being opened, until the helper reports
# app -> {at, data}: a form that asked the candidate to sign in. The helper waits on the page and
# fills it once they have, even after the page has loaded again (Workday signs in, then moves on).
_signin = {}
SIGNIN_WAIT = 1800  # legacy in-memory window; the durable session (fillsession.py)
# keeps waiting for a week, across browser and app restarts
_stale = {}  # home -> when a helper of an earlier build last asked for forms
# app -> {at, data, hosts}: a form filled and handed over (upstream ce67dba).
# Its later pages (a CV upload that loads afresh, same tab or a new one) are
# filled from the same answers for a day; never after sent/declined.
_followed = {}
_opening = set()  # apps with an open_filled in flight: one slot, one owner
_done_seen = {}  # app -> (result fingerprint, claim marker, at): duplicate done is a no-op


def _follow(app_id, data, hosts):
    _followed[app_id] = {"at": time.time(), "data": data, "hosts": list(hosts)}


def _gone(app_id):
    try:
        with state.db() as connection:
            row = connection.execute(
                "SELECT park_reason FROM applications WHERE id = ?", (app_id,)).fetchone()
            sent = connection.execute(
                "SELECT 1 FROM application_outcomes WHERE application_id = ? LIMIT 1",
                (app_id,)).fetchone()
        return bool(sent or (row and (row["park_reason"] or "").startswith("DISMISSED")))
    except Exception:  # noqa: BLE001 - a bare test database: not gone
        return False


def script():
    """fill.js with the form walker's own field reader put in."""
    def squeeze(text):  # comment lines out first: one of them names the placeholder
        return "\n".join(line for line in text.splitlines()
                         if line.strip() and not line.lstrip().startswith("//"))

    return (squeeze(SCRIPT.read_text("utf-8")).replace("__INSPECT__", forms.INSPECT)
            .replace("__LEDGER__", forms.LEDGER_JS))


def _account_confirmed(folder, url):
    try:
        from .. import structure

        host = urlsplit(str(url or "")).hostname or ""
        return bool(host and structure.has_trait(folder, host, "account_confirmed"))
    except Exception:  # noqa: BLE001
        return False


def payload(app_id):
    """What fill.js needs: the answers by field label, the form's address and the files."""
    if not APP_ID.fullmatch(app_id):
        raise ValueError("Unknown application.")
    folder = state.folder()
    with state.db() as connection:
        package = tracking.ready_package(connection, folder, app_id)
        sent = connection.execute("SELECT 1 FROM application_outcomes WHERE application_id = ? "
                                  "LIMIT 1", (app_id,)).fetchone()
    if sent:  # a second filled form would invite a second application
        raise ValueError("This application is already on record as sent, so its form is not "
                         "filled in again.")
    try:
        saved = json.loads((folder / "applications" / app_id / "answers.json").read_text("utf-8"))
    except (OSError, ValueError):
        saved = {}
    try:  # answers prepared from a profile/CV/job that has changed are dropped
        from . import ahead as _ahead  # noqa: PLC0415 - ahead imports handoff late
        saved = _ahead.fresh(saved, folder, app_id)
    except Exception:  # noqa: BLE001,S110 - prepared answers stand if unsure
        pass
    session = fillsession.get(folder, app_id)
    if session and session.get("answers"):
        # the session's copy rescues prepared answers if answers.json was lost;
        # anything saved since still wins
        saved = {**saved, "answers": {**session["answers"], **(saved.get("answers") or {})}}
    url = forms.safe_url(resolve(saved.get("form_url") or package.get("apply_url"),
                                 package.get("company")) or "")
    how = eures_how(url)
    if how is not None:  # still the EURES page: it has no form, so say how to apply instead
        raise ValueError(eures_message(how))
    documents = []
    for kind in ("cv", "letter"):
        path = folder / "applications" / app_id / f"{kind}.pdf"
        if path.is_file() and path.stat().st_size <= MAX_FILE:
            documents.append({"kind": kind, "name": naming.display_name(path),
                              "type": "application/pdf",
                              "b64": base64.b64encode(path.read_bytes()).decode("ascii")})
    return {
        "app": app_id, "company": package.get("company") or "", "url": url,
        "site": forms.site_of(urlsplit(url).hostname),
        "allowed_hosts": [h for h in [urlsplit(url).hostname] if h],
        # the posting's own button that opens its form, by every name Visaly knows for it
        "start": list(dict.fromkeys([*forms.recipe_for(folder, url)[2]["start"],
                                     *formtypes.starts(url)])),
        "platform": formtypes.of(url)["id"],
        # every platform's own opening buttons by host: a posting found on a job board
        # (s1jobs) leads to the employer's system (SmartRecruiters: "I'm interested")
        "starts_by_site": formtypes.starts_by_site(),
        # whether the AI can answer this form's questions, said on the form when it cannot
        "writer": hosts.ready(),
        "answers": own_first(folder, saved.get("answers") or {}),
        "ai": ai_written(folder, saved),  # answers the AI wrote: marked for the candidate to check
        # answers an earlier, looser rule wrote: taken out of the page if they are still there
        "withdrawn": withdrawn(saved.get("answers") or {}),
        "files": documents,
        # the resumable session: what was already filled/parked, and how long a
        # gate will be waited for (the helper polls slowly, then resumes by itself)
        "session": ({"state": session["state"], "filled": session.get("filled") or [],
                     "parked": session.get("parked") or [],
                     "ledger": session.get("ledger") or {},
                     "steps": session.get("steps") or {},
                     "progress": session.get("step") or ""} if session else None),
        "signin_wait": (fillsession.heartbeat(folder, app_id) or {}).get("expires_in")
                       if session else None,
        # wrong-account check (Bit 13): the candidate's own name/email, so
        # the helper can compare locally against what the page shows; the
        # observed identity never leaves the page. A host the candidate
        # confirmed (shared/family account) is not asked about again.
        "identity": forms.expected_identity(folder, app_id),
        "account_confirmed": _account_confirmed(folder, url),
        **cv_entries(folder / "applications" / app_id / "doc-model.json"),
        **learned_parts(url),
    }


def learned_parts(url):
    """What earlier forms taught (formlearn.py): the recipes for controls the reader cannot
    read, by kit, and this site's traits (`upload_wait`: the CV goes in a little later)."""
    from .. import formlearn  # noqa: PLC0415

    folder = state.folder()
    try:
        traits = formlearn.traits_for(folder, urlsplit(str(url or "")).hostname)
        return {"recipes": formlearn.usable_recipes(folder), "upload_wait": "upload_wait" in traits}
    except (OSError, ValueError):
        return {"recipes": {}, "upload_wait": False}


def source_of(label, report, record=None):
    """Who wrote an answer: the resolver's word for it, or, for one written for this form
    before, what was kept with it then."""
    source = (report.get("sources") or {}).get(label) or "rules"
    if source == "earlier":
        source = ((record or {}).get("sources") or {}).get(label) or "rules"
    return source


def ai_written(folder, saved):
    """The prepared answers the AI wrote, by label: marked on the form for the candidate to
    check. Never one the candidate's own saved answer has replaced."""
    answers, sources = saved.get("answers") or {}, saved.get("sources") or {}
    own = own_first(folder, answers)
    return sorted(label for label, value in own.items()
                  if sources.get(label) == "model" and str(answers.get(label)) == value)


def withdrawn(answers):
    """Answers Visaly once wrote that were wrong (the salary looked for, given as the current
    salary): the helper clears them from a page that still shows them."""
    return {label: str(value) for label, value in answers.items()
            if str(value).strip() and screening.misplaced(label, value, answers)}


def own_first(folder, answers):
    """The answers written for this form when it was prepared, with the candidate's own saved
    answers in their place where there is one: they may have answered since, in fewer words
    (a plain "Yes" for a list, not a sentence written for another country)."""
    bank = screening.load_bank(folder)
    out = {}
    for label, value in answers.items():
        if screening.misplaced(label, value, answers):
            continue
        own = bank.get(screening.input_key(label)) or {}
        if own.get("source") == "candidate" and own.get("value") and \
                not screening.misplaced(label, own["value"], answers):
            value = own["value"]
        if str(value).strip():
            out[label] = str(value)
    return out


EDUCATION = re.compile(r"^(?P<degree>.+?)\s+[–-]\s+(?P<school>[^,]+),.*?(?P<start>\d{4})\s*[–-]\s*(?P<end>\d{4})")
PROGRAMME = re.compile(r"^(?P<school>.+?)\s+[–-]\s+(?P<field>.+?),\s*(?P<end>\d{4})\s*$")


def cv_entries(path):
    """The work history and education exactly as the CV shows them, for forms that read the CV
    themselves and put things in the wrong place (Workday's My Experience)."""
    try:
        blocks = json.loads(path.read_text("utf-8"))["cv"]["blocks"]
    except (OSError, ValueError, KeyError):
        return {"history": [], "education": []}
    history, education, role = [], [], None
    for block in blocks:
        if block.get("type") == "role":
            title = block.get("title") or ""
            rest = block["text"][len(title):].lstrip(", ") if block["text"].startswith(title) else ""
            company, _, city = rest.rpartition(", ")
            dates = [part.strip() for part in re.split(r"[–-]", block.get("dates") or "", maxsplit=1)]
            role = {"title": title, "company": company or rest, "city": city if company else "",
                    "from": dates[0] if dates else "", "to": dates[1] if len(dates) > 1 else "",
                    "current": len(dates) > 1 and dates[1].lower() == "present", "description": ""}
            history.append(role)
        elif block.get("type") == "bullet" and role is not None and (block.get("fit") or {}).get(
                "role") is not None:
            role["description"] = (role["description"] + "\n" + block["text"]).strip()
        elif block.get("type") == "heading":
            role = None
        if block.get("section") == "education" and block.get("type") == "paragraph":
            text = re.sub(r"\s*\([^()]*\)\s*$", "", block["text"]).strip()
            found = EDUCATION.match(text)
            if found:
                degree, _, field = found["degree"].partition(" ")
                if field.startswith("("):  # "BBA (Hons.) Marketing"
                    honours, _, field = field.partition(") ")
                    degree = f"{degree} {honours})"
                education.append({"school": found["school"].strip(), "degree": degree.strip(),
                                  "field": field.strip(), "from": found["start"], "to": found["end"]})
                continue
            found = PROGRAMME.match(text)
            if found:
                education.append({"school": found["school"].strip(), "degree": "Certificate",
                                  "field": found["field"].strip(), "from": "", "to": found["end"]})
    return {"history": history, "education": education}


def playwright_cache():
    """Where `playwright install chromium` puts its browsers on this computer."""
    if sys.platform == "darwin":
        return Path.home() / "Library/Caches/ms-playwright"
    chosen = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if chosen and chosen != "0":
        return Path(chosen)
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "ms-playwright"
    return Path.home() / ".cache/ms-playwright"


BROWSER_PATTERNS = {
    "darwin": ("chromium-*/chrome-mac*/Google Chrome for Testing.app/Contents/MacOS/"
               "Google Chrome for Testing",
               "chromium-*/chrome-mac*/Chromium.app/Contents/MacOS/Chromium"),
    "win32": ("chromium-*/chrome-win*/chrome.exe",),
}


def browser_binary():
    """The plain browser for Visaly's own window: the one installed with Playwright. (Google
    Chrome itself no longer loads a helper from a folder, so it is not used here.)"""
    patterns = BROWSER_PATTERNS.get(sys.platform, ("chromium-*/chrome-linux*/chrome",))
    for pattern in patterns:
        found = sorted(playwright_cache().glob(pattern))
        if found:
            return found[-1]
    if sys.platform == "win32":  # installed into Visaly's own folder, where the installer puts it
        raise ValueError("The browser part that opens filled forms is missing. In the Visaly "
                         "folder run: powershell -ExecutionPolicy Bypass -File .\\install.ps1")
    raise ValueError("The browser part that opens filled forms is missing. In a terminal run: "
                     "playwright install chromium")


def _token_root(root=None):
    """Where the pairing pass lives. Before a candidate profile exists
    (the Chrome set-up step comes first), it lives in the data root so
    the person is never told to go write their name and email and come
    back for a code; known() accepts that pass alongside the
    candidate's own, and rotation replaces both."""
    if root is not None:
        return Path(root)
    try:
        return state.folder()
    except Exception:
        from ..db import data_root
        return data_root()


def token(root=None):
    """The helper's pass for Visaly's own addresses. Kept, so an open browser still works
    after Visaly restarts."""
    path = _token_root(root) / "browser" / "filler.token"
    try:
        value = path.read_text("utf-8").strip()
        if value:
            # Tighten a folder/file created before these modes were set (Bit 27).
            for target, mode in ((path.parent, 0o700), (path, 0o600)):
                try:
                    target.chmod(mode)
                except OSError:
                    pass
            return value
    except OSError:
        pass
    # Missing or empty (an interrupted write): an empty pass is no pass,
    # so make a real one instead of reporting pairing-ready on "".
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _write(path, secrets.token_urlsafe(24))
    value = path.read_text("utf-8").strip()
    if not value:
        raise OSError("the pairing pass could not be kept")
    return value


def rotate_token(root=None):
    """Replace the helper's pass (Bit 30): the old pairing code stops working
    at once, for the extension and Visaly's own browser alike. Re-pair the
    extension with the new code (`ja forms extension-pairing`); Visaly's own
    browser picks the new pass up next time it opens a form. Returns the new
    code. The code itself is never logged."""
    path = _token_root(root) / "browser" / "filler.token"
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _write(path, secrets.token_urlsafe(24))
    # The pre-profile pass stops working too, or rotation would lie.
    try:
        from ..db import data_root
        early = data_root() / "browser" / "filler.token"
        if early != path and early.is_file():
            _write(early, secrets.token_urlsafe(24))
            early.chmod(0o600)
    except Exception:
        pass
    for target, mode in ((path.parent, 0o700), (path, 0o600)):
        try:
            target.chmod(mode)
        except OSError:
            pass
    return path.read_text("utf-8").strip()


def identity():
    """Who is answering on this number, for the extension's pairing probe.
    No code, no candidate detail — just enough for the extension to tell
    Visaly from another local service, and a current Visaly from a stale
    one, before it sends the pairing code anywhere."""
    try:
        ready = bool(token().strip())
    except Exception:  # noqa: BLE001 - say not-ready, never 500 the probe
        ready = False
    # Provenance without leaking the path: hash of this copy's root,
    # so the launcher can tell THIS install from another copy with
    # the same build stamp (Bit 52 audit).
    import hashlib
    root = Path(__file__).resolve().parents[3]
    root_hash = hashlib.sha256(
        str(root).encode("utf-8")).hexdigest()[:16]
    return {"app": "Visaly", "pairing_protocol": PAIRING_PROTOCOL,
            "extension_build": EXTENSION_BUILD,
            "server_build": EXTENSION_BUILD, "pairing_ready": ready,
            "root_hash": root_hash, "pid": __import__("os").getpid()}


def known(given):
    """Whether a request carries the helper's pass: the candidate's own,
    or the pre-profile pass issued during Chrome set-up. A token file that
    cannot be read or made is a plain "no", never a server error the
    extension can only report as "something went wrong"."""
    given = str(given or "")
    if not given.strip():
        return False  # an empty pass never matches, even an empty file
    try:
        current = token()
    except Exception:  # noqa: BLE001
        current = ""
    if current and secrets.compare_digest(given, current):
        return True
    try:
        from ..db import data_root
        early = (data_root() / "browser" / "filler.token").read_text(
            "utf-8").strip()
    except Exception:
        return False
    return bool(early) and secrets.compare_digest(given, early)


def _write(path, text):
    """Whole or not at all, and only when it changed: a browser may be reading the file."""
    try:
        if path.read_text("utf-8") == text:
            return
    except OSError:
        pass
    # Unique temp + owner-only mode at creation: concurrent writers
    # cannot clobber each other's temp, and no process-global umask
    # is borrowed (it raced every other thread's file creation).
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_name(
        f".{path.name}.{os.getpid()}.{secrets.token_hex(6)}.tmp")
    try:
        handle = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        desktop.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _plan(home):
    """The helper's loader and manifest, and the build mark of the two."""
    hosts = ["http://127.0.0.1/*", "http://localhost/*", "https://*/*"]
    permissions = ["scripting", "sidePanel", "storage", "tabs"]
    manifest = {
        "manifest_version": 3, "name": "Visaly form filler",
        "description": "Fills in the application form Visaly opened, from Visaly on this computer. "
                       "It never presses Submit.",
        "permissions": permissions, "host_permissions": hosts,
        "background": {"service_worker": "loader.js"},
        "action": {"default_title": "Visaly"},
        "side_panel": {"default_path": "panel.html"},
    }
    loader = (LOADER.replace("__PORT__", str(PORT)).replace("__TOKEN__", token())
              .replace("__HOME__", home))
    build = hashlib.sha256((loader + json.dumps(manifest, sort_keys=True)).encode("utf-8")
                           ).hexdigest()[:12]
    manifest["version"] = f"1.{int(build[:4], 16)}.{int(build[4:8], 16)}"
    return loader.replace("__BUILD__", build), manifest, build


def build_of(home):
    return _plan(home)[2]


def helper(home):
    """Write the helper for one home. Returns its folder and the build mark of its loader.
    agent.js and fill.js are read by the browser each time, so they are current at once."""
    loader, manifest, build = _plan(home)
    # A folder of its own for each build: a browser can keep running a cached copy of an
    # earlier loader from the same folder, even after a restart (seen 2026-12-13). From a
    # new folder it is a new helper to the browser, so the one started is always today's.
    folder = state.folder() / "browser" / f"{FOLDERS[home]}-{build}"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    _write(folder / "manifest.json", json.dumps(manifest, indent=1))
    _write(folder / "loader.js", loader)
    _write(folder / "agent.js", AGENT.read_text("utf-8"))
    _write(folder / "fill.js", "globalThis.visalyFill = " + script() + ";\n")
    for name in ("panel.html", "panel.js"):  # the Visaly panel: read from disk each time too
        _write(folder / name, (Path(__file__).parent / name).read_text("utf-8"))
    return folder, build


def profile():
    """The one lasting profile of Visaly's browser: sign-ins made there are kept."""
    return state.folder() / "browser" / "visaly-browser"


def _started_with():
    """The helper's build mark that the running browser was started with."""
    return state.folder() / "browser" / "visaly-browser.build"


def extension_seen(root=None):
    """Last paired-extension hello: proof for the setup screen. Time, build
    and permission state only — never the pairing code or page addresses."""
    roots = []
    try:
        roots.append(Path(root) if root is not None else state.folder())
    except Exception:
        pass
    try:
        from ..db import data_root
        if data_root() not in roots:
            roots.append(data_root())
    except Exception:
        pass
    best = {}
    for base in roots:
        try:
            data = json.loads((base / "browser" /
                               "extension-seen.json").read_text("utf-8"))
            if isinstance(data, dict) and data.get("at") \
                    and str(data["at"]) > str(best.get("at") or ""):
                best = data  # newest hello wins, whichever root kept it
        except Exception:
            continue
    return best


def hello(home, given, build=None, permission=None):
    """From the helper when its browser starts. A paired extension hello is
    recorded (time/build/permission only) so setup can show proof instead
    of asking the person to guess whether pairing worked."""
    ok = bool(known(given) and home in HOMES)
    if ok and home == "extension":
        try:
            folder = _token_root() / "browser"
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            perm = permission if isinstance(permission, dict) else {}
            try:
                kept = json.loads((folder / "extension-seen.json")
                                  .read_text("utf-8"))
                if not isinstance(kept, dict):
                    kept = {}
            except Exception:
                kept = {}
            kept_perm = kept.get("permission") \
                if isinstance(kept.get("permission"), dict) else {}
            # An empty hello (no build, no permission state) refreshes
            # the time only: it must not erase the build/permission
            # proof a fuller hello already gave.
            # An "unknown"/missing permission check never overwrites
            # a decided state a fuller hello already proved.
            if str(perm.get("state") or "") in ("", "unknown") \
                    and kept_perm.get("state") not in ("", "unknown", None):
                perm = {"state": kept_perm.get("state"),
                        "https": kept_perm.get("https"),
                        "tabs": kept_perm.get("tabs"),
                        "canAutoFill": kept_perm.get("can_auto_fill")}
            record = {
                "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "build": str(build or kept.get("build") or "")[:40],
                "permission": {
                    "state": str(perm.get("state")
                                 or kept_perm.get("state") or "")[:30],
                    "https": bool(perm.get("https")) if perm.get("state")
                             else bool(kept_perm.get("https")),
                    "tabs": bool(perm.get("tabs")) if perm.get("state")
                            else bool(kept_perm.get("tabs")),
                    "can_auto_fill": bool(perm.get("canAutoFill"))
                                     if perm.get("state")
                                     else bool(kept_perm.get("can_auto_fill")),
                },
            }
            _write(folder / "extension-seen.json", json.dumps(record))
        except Exception as error:
            # Proof recording must never break the hello itself,
            # but it must never be silent either (bit 84): setup
            # proof depends on this record.
            print("Visaly could not record the extension hello "
                  f"proof: {error}")
    return ok


def pending(home, given, build=None):
    """For the helper: the postings Visaly has just opened (addresses only). A helper with
    another loader than today's is given none."""
    if not known(given) or home not in HOMES:
        return None
    # the packaged extension carries its own build stamp; pairing token is the gate
    current = home == "extension" or build == build_of(home)
    with _lock:
        live = [{"app": app, "url": slot["data"]["url"]} for app, slot in _slots.items()
                if slot["result"] is None and time.time() - slot["at"] < WAIT]
        live += [{"app": app, "url": kept["data"]["url"]} for app, kept in _signin.items()
                 if app not in _slots and time.time() - kept["at"] < SIGNIN_WAIT]
        known_apps = {form["app"] for form in live}
        # durable sessions still waiting for the candidate's sign-in, however long
        # ago they parked: any page load in Visaly's browser can resume them
        live += [{"app": kept["app_id"], "url": kept["url"], "waiting": True}
                 for kept in fillsession.waiting(state.folder())
                 if kept["app_id"] not in known_apps]
        # a tab that crashed, reloaded or was restored after its form was
        # filled (or while it was filling) is offered its session again, so
        # the fill resumes from the saved answers (Bit 22); the agent only
        # takes it on the form's own address or its claimed tab
        known_apps = {form["app"] for form in live}
        live += [{"app": kept["app_id"], "url": kept["url"], "surviving": True}
                 for kept in fillsession.resumable(state.folder())
                 if kept["app_id"] not in known_apps and not _gone(kept["app_id"])]
        later = [{"app": app, "hosts": kept["hosts"],
                  "url": (kept.get("data") or {}).get("url") or ""}
                 for app, kept in _followed.items()
                 if time.time() - kept["at"] < REMEMBER and app not in _slots
                 and not _gone(app)]
        if not current:  # an earlier helper is still running: open_filled says so at once
            _stale[home] = time.time()
    return {"forms": live if current else [], "later": later if current else [],
            "receipts": RECEIPTS}


# At most two of the open form's AI calls at once: a slow batch of answers no longer
# queues the small button/choice questions behind it, and the writer is not flooded.
_asking = threading.BoundedSemaphore(2)

# The form's questions to the AI run as jobs: the helper sends them, gets the answer when it
# is ready within a few seconds, or "still working" and asks again with the same questions.
# No request waits minutes (and is given up on while the AI still works), and asking again
# never starts the same work twice.
_jobs = {}  # key -> {"done": Event, "result": ..., "at": started, "seconds": typical}
JOB_INLINE = 6  # seconds a request waits for its job before it says "still working"
JOB_KEEP = 900  # seconds a finished job's answer is kept for the helper to collect
JOB_GRACE = 30  # seconds a collected answer can be collected again (a lost reply)
JOB_FAIL_GRACE = 5  # a failed job is forgotten quickly, so asking again retries it


def _job(key, work, typical=60, grace=None):
    """The answer of `work()` for this key: at once when it is done within JOB_INLINE seconds,
    else {"pending": True, "seconds": about how long is left}. The same key asks for the same
    job, which runs once. A finished answer stays collectable for JOB_GRACE seconds, so a
    reply lost on its way to the helper is collected again instead of the AI being asked
    twice; a failed job is forgotten sooner, so asking again retries it. Failure is said
    plainly ({"failed": True}) rather than as silence the helper must guess at."""
    now = time.time()
    with _lock:
        # Only a finished job is evicted: a running AI call past
        # JOB_KEEP is still the one job for its key, and evicting it
        # would start a duplicate call for the same questions.
        for old in [k for k, j in _jobs.items()
                    if j["done"].is_set()
                    and (now - j["at"] > JOB_KEEP
                         or (j.get("collected")
                             and now - j["collected"] > j["grace"]))]:
            _jobs.pop(old, None)
        job = _jobs.get(key)
        if job is None:
            job = _jobs[key] = {"done": threading.Event(), "result": None, "at": now,
                                "seconds": typical, "collected": None,
                                "grace": JOB_GRACE if grace is None else grace}

            def run():
                try:
                    job["result"] = work()
                    if job["result"] is None:
                        job["result"] = {"failed": True}
                    if isinstance(job["result"], dict) and (
                            job["result"].get("failed") or job["result"].get("busy")):
                        # "busy"/failed is not an answer to keep: asking again must retry
                        job["grace"] = min(job["grace"], JOB_FAIL_GRACE)
                except Exception:  # noqa: BLE001 - the helper is told it failed, never hangs
                    job["result"] = {"failed": True}
                    job["grace"] = min(job["grace"], JOB_FAIL_GRACE)
                finally:
                    job["done"].set()

            threading.Thread(target=run, daemon=True, name="visaly-form-ai").start()
    if job["done"].wait(JOB_INLINE):
        with _lock:
            job["collected"] = job["collected"] or time.time()
        return job["result"]
    return {"pending": True, "seconds": max(5, round(job["seconds"] - (time.time() - job["at"])))}


def _key(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode("utf-8")).hexdigest()
TYPES = {"text", "textarea", "email", "tel", "url", "number", "date", "select", "combobox",
         "radio", "checkbox"}


# tasks that call the candidate's writer: only these keep a form's questions from it. A job
# search, or the handover that is filling this very form, never calls it; counting them left
# every unanswered field to the candidate while a long search ran.


def _ai_host():
    """(host, busy): the candidate's cloud writer for the open form. The candidate is waiting
    at the form, so its questions go first: a background call already running is not waited
    for (the form's call runs beside it), and background calls not yet started wait for the
    form's. A writer that reached its usage limit gives way to the other one. `busy` stays
    for the helper's older pages; it is no longer set."""
    from . import extract  # noqa: PLC0415 - extract loads the reading tools

    host = extract.cloud_host()
    if host and hosts.limited(host):
        host = hosts.fallback(host) or host
    if host:
        hosts.form_waiting()
    return host, None


def _ai_log(kind, ref, host_name, tier, est_in, est_out, outcome):
    with screening.transaction(state.folder()) as connection:
        hosts.record(connection, kind, ref, host_name, tier, est_in, est_out, outcome)


def _resolver(app_id):
    """Answers for one application's form: the answer bank, the candidate's standing
    answers and rules, and the AI (the candidate's cloud writer) only when nothing else knows
    and no other Visaly task is using it."""
    host, busy = _ai_host()
    answer = screening.resolver_for(state.folder(), app_id, host=host)
    answer.busy = busy
    return answer


def more(app_id, fields, given, job=None, best=False):
    """For the helper: answers to questions on the live form that the saved answers did not
    cover. Only for a form Visaly is filling or has just handed over. `best`:
    the candidate pressed "Fill the rest with the AI". New answers are kept
    with the application's answers (and good ones in the answer bank), so the next form
    with the same question is filled at once."""
    if not known(given) or not APP_ID.fullmatch(str(app_id)) or not isinstance(fields, list):
        return None
    # also a form that waited for the candidate's sign-in, email or robot check: its boxes
    # are asked for only once they have finished that step
    if not _live(app_id, given):
        return None
    asked = []
    for field in fields[:40]:
        if not isinstance(field, dict) or field.get("type") not in TYPES:
            continue
        label = " ".join(str(field.get("label") or "").split())[:300]
        if not label or PRIVATE.search(label):
            continue
        extra = {name: " ".join(str(field[name]).split())[:300]
                 for name in ("hint", "section", "error") if field.get(name)}
        if field.get("tried"):  # an answer the form refused: whole, so it can be corrected
            extra["tried"] = str(field["tried"])[:8000]
        if str(field.get("max_chars") or "").isdigit():
            extra["max_chars"] = int(field["max_chars"])
        # what the page coded the box as (its autocomplete token, its name or id): letters,
        # digits and separators only
        for name in ("auto", "code"):
            if field.get(name):
                extra[name] = re.sub(r"[^\w\- ]", " ", str(field[name]))[:80].strip()
        if field.get("named"):
            extra["named"] = True
        asked.append({"label": label, "type": field["type"], "required": bool(field.get("required")),
                      "options": [str(o)[:200] for o in (field.get("options") or [])][:60], **extra})
    if not asked:
        return {"answers": {}, "unanswered": []}

    aliased = _aliased(asked)  # the same question in other words, joined by `ja forms learn`

    def work():
        values, report, answer = dict(aliased), {}, None
        try:
            with _asking, hosts.purpose("answering questions on your open form", hosts.FORM):
                answer = _resolver(app_id)
                rest = [q for q in asked if q["label"] not in aliased]
                asked_now = (answer(rest, best=True) if best else answer(rest)) if rest else {}
                values = {**aliased, **(asked_now or {})}
                report = getattr(answer, "report", None) or {}
        except Exception:  # noqa: BLE001 - known answers still fill; the rest park, not break
            report = {"parked": [{"label": q["label"], "reason": "AI_FAILED",
                                  "why": "the AI did not answer: these are left for you"}
                                 for q in asked if q["label"] not in values and q["required"]],
                      "ai_failed": len(asked)}
        finally:
            hosts.form_waiting(False)
        # a best guess is for this page, outlined to check: never kept with the
        # application, so it cannot refill a later page unasked
        guessed = set(report.get("guessed") or [])
        # Bit 18: the best-guess *labels* are kept for the trust check's
        # warning; the guessed values still never are.
        record = keep_answers(state.folder(), app_id, asked,
                              {k: v for k, v in values.items() if k not in guessed}, report,
                              best_guesses=sorted(guessed))
        return {"answers": {label: str(value) for label, value in values.items()},
                "unanswered": [p["label"] for p in report.get("parked", [])],
                # where each answer came from: "model" marks the ones the AI wrote
                "sources": {label: ("best-guess" if label in guessed
                                    else source_of(label, report, record))
                            for label in values},
                **({"best_guesses": sorted(guessed)} if guessed else {}),
                # why a question is left to the candidate, where Visaly can say more
                "why": {p["label"]: p["why"] for p in report.get("parked", []) if p.get("why")},
                "busy": getattr(answer, "busy", None) or False,
                **({"failed": True} if report.get("ai_failed") and not values else {})}

    kind = "answer_question_long" if any(q["type"] == "textarea" for q in asked) else "answer_question"
    return _job(_key("answer" + ("-best" if best else ""), app_id, asked, job), work, hosts.typical_seconds(kind),
                grace=JOB_GRACE if job else 0)


def _aliased(asked):
    """Answers from the candidate's own answer to the same question in other words (a label
    alias in learned.json), for typed boxes or where the form offers that answer as a choice.
    Never a sensitive question, never where the bank already has this wording."""
    from .. import formlearn  # noqa: PLC0415

    folder = state.folder()
    try:
        bank = screening.load_bank(folder)
        out = {}
        for q in asked:
            if formlearn.sensitive(q["label"]) or screening.input_key(q["label"]) in bank:
                continue
            value = formlearn.alias_answer(folder, q["label"], bank)
            if value and (q["type"] in ("text", "textarea", "email", "tel", "url")
                          or value in q.get("options", [])):
                out[q["label"]] = value
        return out
    except (OSError, ValueError):
        return {}


def _live(app_id, given):
    if not known(given) or not APP_ID.fullmatch(str(app_id)):
        return False
    with _lock:
        if app_id in _slots or app_id in _handed() or app_id in _signin or app_id in _followed:
            return True
    session = fillsession.get(state.folder(), app_id)
    return bool(session and session["state"] in ("filling", *fillsession.WAITING))


def _host_of(app_id):
    """The site of the form Visaly opened for this application."""
    with _lock:
        held = _slots.get(app_id) or _signin.get(app_id)
        if held:
            return (urlsplit(held["data"].get("url") or "").hostname or "").lower()
        return ((_handed().get(app_id) or {}).get("hosts") or [""])[0]


def _plain(text, limit):
    return " ".join(str(text or "").split())[:limit]


def _local_pick(kind, payload, validate):
    """The local model (Qwen3 4B on this computer) as a fallback for the two picking jobs:
    which choice says the same as an answer, and which button opens the form. Both are
    choices from a list Visaly supplied, checked by the same validator as the cloud
    writer's pick, so a wrong local answer can only park the field, never invent one.
    Returns the validated value, or None when no local model is ready or it fails."""
    try:
        from . import localmodel  # noqa: PLC0415

        if localmodel.status().get("state") != "ready":
            return None
        from ..writer import llm  # noqa: PLC0415
        from . import extract  # noqa: PLC0415

        name, model = extract.provider()
        schema = ({"type": "object", "properties": {
                       "choices": {"type": "object",
                                   "additionalProperties": {"type": ["string", "null"]}}},
                   "required": ["choices"]}
                  if kind == "choose_option" else
                  {"type": "object", "properties": {
                       "label": {"type": ["string", "null"]},
                       "kind": {"type": "string", "enum": ["start", "next", "submit"]}},
                   "required": ["label", "kind"]})
        raw = llm.complete(name, model, "Answer with one JSON object only.",
                           hosts.build_prompt(kind, payload),
                           temperature=0.1, schema=schema, max_tokens=700)
        return validate(raw)
    except Exception:  # noqa: BLE001 - a fallback that fails is just no fallback
        return None


def guide(app_id, body, given, job=None):
    """From the helper: none of the known buttons opens the form on this page. The AI picks
    the visible control that opens it, from their texts only; controls that send, sign in,
    apply through another service or handle cookies are never offered (forms.AVOID), and the
    helper never presses one that sends a form whatever the AI says. Once the pick has opened
    the form it is kept for the site (forms.remember_start), so the AI is asked once."""
    if not _live(app_id, given) or not isinstance(body, dict):
        return None
    controls = [_plain(text, 120) for text in (body.get("controls") or [])[:80]]
    controls = [text for text in dict.fromkeys(controls) if text and not forms.AVOID.search(text)][:50]
    if not controls:
        return {"label": None}
    host, busy = _ai_host()
    from .. import guide as model  # noqa: PLC0415

    page = {"title": _plain(body.get("title"), 120), "site": _plain(body.get("site"), 120)}

    def work():
        try:
            with _asking, hosts.purpose("finding the button that opens your form", hosts.FORM):
                advise = model.advisor(host, log=_ai_log) if host else None
                pick = (advise("start", controls, page) or {}) if advise else {}
        except Exception:  # noqa: BLE001 - no pick is a park, not a break
            pick = {}
        finally:
            hosts.form_waiting(False)
        label = pick.get("label")
        if label not in controls or pick.get("kind") != "start":
            def validate_local(result):
                picked = result.get("label")
                if picked is not None and picked not in controls:
                    raise ValueError("label must be one of the controls, or null")
                if result.get("kind") not in ("start", "next", "submit"):
                    raise ValueError("kind must be start, next or submit")
                return {"label": picked, "kind": result["kind"]}

            local = _local_pick("guide_browser",
                                {"looking_for": "start", "page": page, "controls": controls},
                                validate_local) or {}
            label, pick = local.get("label"), local
        return {"label": label if label in controls and pick.get("kind") == "start" else None}

    return _job(_key("guide", app_id, controls, page, job), work,
                hosts.typical_seconds("guide_browser"), grace=JOB_GRACE if job else 0)


def choose(app_id, fields, given, job=None):
    """From the helper: answers that are none of a list's choices as written ("Bachelor's"
    against "Bachelor of Science (BSc)"), or a type-and-pick box whose suggestions did not
    start with the answer. The AI picks the choice that says the same, or none: never one
    that says more than the answer. The picks are kept with the application's answers."""
    if not _live(app_id, given) or not isinstance(fields, list):
        return None
    asked = []
    for field in fields[:30]:
        if not isinstance(field, dict):
            continue
        label, want = _plain(field.get("label"), 300), _plain(field.get("answer"), 300)
        options = [o for o in dict.fromkeys(_plain(o, 200) for o in (field.get("options") or [])[:80]) if o]
        if label and want and options and not PRIVATE.search(label):
            asked.append({"label": label, "answer": want, "options": options,
                          "kind": _plain(field.get("kind"), 20)})
    if not asked:
        return {"choices": {}}
    from .. import formlearn  # noqa: PLC0415

    # choices the compiler learnt from earlier forms (`ja forms learn`): no AI for those
    folder = state.folder()
    known_picks = {field["label"]: pick for field in asked
                   if (pick := formlearn.synonym_for(folder, field["answer"], field["options"]))}
    asked = [field for field in asked if field["label"] not in known_picks]
    if not asked:
        keep_answers(folder, app_id, [{"label": label} for label in known_picks], known_picks, {})
        return {"choices": known_picks}
    host, busy = _ai_host()
    by_label = {field["label"]: field for field in asked}

    def validate(result):
        choices = result.get("choices")
        if not isinstance(choices, dict):
            raise ValueError('"choices" must be an object of question label to one option or null')
        kept = {}
        for label, option in choices.items():
            if label not in by_label:
                raise ValueError(f"{label!r} is not one of the questions")
            if option is None:
                continue
            if option not in by_label[label]["options"]:
                raise ValueError(f"{option!r} is not one of the options of {label!r}: copy one exactly")
            kept[label] = option
        return kept

    def work():
        with _asking, hosts.purpose("matching your answers to the form's choices", hosts.FORM):
            picked = {}
            if host:
                try:
                    picked, _tier = hosts.ask("choose_option", {"fields": asked}, validate,
                                              host=host, ref=app_id, log=_ai_log)
                except (hosts.TaskFailed, hosts.HostError, hosts.HostLimit):
                    picked = {}
            if len(picked) < len(asked):  # the local model tries what the writer could not
                rest = [f for f in asked if f["label"] not in picked]
                local = _local_pick("choose_option", {"fields": rest}, validate)
                if local:
                    picked = {**local, **picked}
            hosts.form_waiting(False)
        if picked:
            try:  # for the compiler: which choice the AI took for which answer
                formlearn.note_choices(state.folder(), app_id, _host_of(app_id),
                                       [(label, by_label[label]["answer"], option)
                                        for label, option in picked.items()])
            except OSError:
                pass
        picked = {**known_picks, **picked}
        if picked:
            keep_answers(state.folder(), app_id, [{"label": label} for label in picked], picked, {})
        return {"choices": picked}

    return _job(_key("choose", app_id, asked, job), work,
                hosts.typical_seconds("choose_option"), grace=JOB_GRACE if job else 0)


_plans = {}  # (app, kit) -> the checked plan the AI gave, kept as a recipe once it worked


def operate(app_id, body, given, job=None):
    """From the helper: a required box the form reader cannot read (a picker drawn from divs),
    with a numbered snapshot of the nodes around it. The AI answers with a plan of at most six
    steps in a fixed language, checked strictly (formlearn.validate_plan); the helper runs it,
    reads the box back and stops at the first step that does not hold. The AI never sees the
    answer to a sensitive question, and never writes an answer: `type` takes ANSWER."""
    from .. import formlearn  # noqa: PLC0415

    if not _live(app_id, given) or not isinstance(body, dict):
        return None
    label, kind = _plain(body.get("label"), 300), str(body.get("kind") or "text")
    if not label or PRIVATE.search(label) or formlearn.NEVER_OPERATE.search(label) or \
            kind not in ("text", "choice"):
        return {"steps": None}
    try:
        nodes = formlearn.clean_nodes(body.get("nodes"))
    except ValueError:
        return {"steps": None}
    kit = str(body.get("kit") or "")
    target = next(node for node in nodes if node["target"])
    if kit != formlearn.kit_of(nodes) or target["type"] in ("password", "file"):
        return {"steps": None}
    private = formlearn.sensitive(label)
    answer = _plain(body.get("answer"), 300)
    host, busy = _ai_host()
    if not host:
        return {"steps": None, "busy": busy or "none"}
    asked = {"question": label, "kind": kind, "answer": None if private else answer or None,
             "answer_withheld": private, "nodes": nodes}

    def validate(result):
        return formlearn.validate_plan(result, nodes, answer=None if private else answer,
                                       private=private)

    def work():
        with _asking, hosts.purpose("working out a box Visaly cannot read", hosts.FORM):
            try:
                steps, _tier = hosts.ask("operate_control", asked, validate, host=host, ref=app_id,
                                         log=_ai_log)
            except (hosts.TaskFailed, hosts.HostError, hosts.HostLimit):
                steps = None
            hosts.form_waiting(False)
        if steps:
            recipe = formlearn.generalise(steps, nodes, answer)
            with _lock:
                # identity + node descriptors ride with the recipe so a later
                # redesign can heal it (Bit 23); words, never the answer
                _plans[(app_id, kit)] = {"steps": recipe, "kind": kind,
                                         "identity": {"label": label, "kind": kind,
                                                      "role": target["role"],
                                                      "type": target["type"],
                                                      "neighbours": [n["text"] for n in nodes
                                                                     if n["text"]][:8]},
                                         "nodes": nodes} if recipe else None
        return {"steps": steps}

    return _job(_key("operate", app_id, label, kind, kit, answer, job), work,
                hosts.typical_seconds("operate_control"), grace=JOB_GRACE if job else 0)


def operated(app_id, body, given):
    """From the helper: how a recipe or the AI's plan went on the page (read back or not). A
    plan that worked becomes a recipe for its kit; a recipe that failed twice is quarantined."""
    from .. import formlearn  # noqa: PLC0415

    if not _live(app_id, given) or not isinstance(body, dict):
        return None
    kit, ok, used = str(body.get("kit") or ""), body.get("ok") is True, body.get("used")
    with _lock:
        plan = _plans.pop((app_id, kit), None) if used == "ai" else None
    host = _plain(body.get("host"), 120)
    if used == "ai" and plan and ok:  # a plan that failed is simply not kept
        entry = formlearn.recipe_result(state.folder(), kit, True, steps=plan["steps"], host=host,
                                        kind=plan["kind"], identity=plan.get("identity"),
                                        nodes=plan.get("nodes"))
    elif used == "healed":
        # Bit 23: the helper re-found a redesigned control, remapped the
        # recipe's steps and read the fill back. Only a verified heal is
        # written, as a new version; a failed heal attempt changes nothing
        # (the old recipe may still be right elsewhere) and parks plainly.
        old_kit = str(body.get("old_kit") or "")
        steps = body.get("steps") if isinstance(body.get("steps"), list) else None
        entry = formlearn.heal_recipe(state.folder(), old_kit, kit, steps,
                                      identity=body.get("identity"),
                                      nodes=body.get("nodes"), host=host,
                                      kind=str(body.get("kind") or "")) if ok else None
        return {"kept": bool(entry), "healed": bool(entry),
                "quarantined": bool(entry and entry.get("quarantined")),
                "words": "" if entry else "the site has changed and Visaly could "
                        "not be sure it found the same box: fill it in yourself"}
    elif used == "recipe":
        entry = formlearn.recipe_result(state.folder(), kit, ok)
    else:
        entry = None
    return {"kept": bool(entry and ok), "quarantined": bool(entry and entry.get("quarantined")),
            "rolled_back": bool(entry and entry.get("rolled_back"))}


def keep_answers(folder, app_id, asked, values, report, **extra):
    """Answers found for an application's form questions, kept with the application, so the
    form fills from them when it opens (and is never asked the same again)."""
    path = folder / "applications" / app_id / "answers.json"
    try:
        record = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        record = {}
    record["answers"] = {**(record.get("answers") or {}), **values}
    # who wrote each answer ("model": the AI), so the form can mark the AI's for checking
    given = {label: source for label, source in (report.get("sources") or {}).items()
             if label in values and source != "earlier"}
    record["sources"] = {**(record.get("sources") or {}), **given}
    record["fields"] = sorted({*(record.get("fields") or []), *(f["label"] for f in asked)})
    record["unknown"] = sorted({*(record.get("unknown") or []), *(report.get("unknown") or [])}
                               - set(record["answers"]))
    record["brief"] = report.get("brief") or record.get("brief")
    record["at"] = state.now()
    record.update(extra)
    if path.parent.is_dir():
        _write(path, json.dumps(record, ensure_ascii=False, indent=1))
    return record


def panel(given):
    """For the Visaly panel beside the form: the forms waiting for the candidate, the one
    being filled and the latest sent. Only to the helper, with its pass."""
    if not known(given):
        return None
    from . import desk  # noqa: PLC0415 - desk reads the campaign

    view = desk.view()
    keep = ("app_id", "company", "title", "country", "code", "headline", "todo",
            "actions", "status")
    forms = []
    for row in view["now"]:
        if row.get("app_id") and row.get("step") == "send":
            forms.append({**{k: row.get(k) for k in keep}, "state": "filling",
                          "progress": row.get("progress")})
    busy = {form["app_id"] for form in forms}
    for row in view["needs_you"]:
        if row["app_id"] in busy:
            continue
        tab = row.get("tab") or {}
        forms.append({**{k: row.get(k) for k in keep},
                      "state": tab.get("state") or "waiting", "filled": tab.get("filled") or 0,
                      "missing": tab.get("missing") or [], "reasons": tab.get("reasons") or {},
                      "note": tab.get("note") or "",
                      "attached": tab.get("attached") or [],
                      "own": "own" in (row.get("actions") or []),
                      "attach": "files" in (row.get("actions") or [])})
    sent = [{k: row.get(k) for k in ("app_id", "company", "title", "at", "status", "code")}
            for row in view["sent"][:4]]
    from .decline import reasons  # noqa: PLC0415

    return {"forms": forms, "sent": sent, "reasons": reasons()}


def _claim_resume(app_id, owner):
    """One tab fills one form (Bit 22): the owning tab reclaims after a
    reload or crash at once; a duplicate tab or duplicate injection is
    refused while the lease lives. No session record (a bare folder) never
    blocks a fill."""
    try:
        folder = state.folder()
    except Exception:  # noqa: BLE001 - no candidate folder: never block a fill
        return True
    if fillsession.get(folder, app_id) is None:
        return True
    return fillsession.claim(folder, app_id, owner=owner, resume=True) is not None


_ATS_SUFFIXES = tuple(sorted(
    suffix for suffix in forms.PUBLIC_SUFFIXES
    if suffix.split(".")[0] in {
        "greenhouse", "lever", "ashbyhq", "workable", "smartrecruiters",
        "recruitee", "teamtailor", "bamboohr", "jobvite", "breezy",
        "pinpointhq", "myworkdayjobs", "icims", "personio",
        "successfactors", "taleo", "oraclecloud", "join", "rippling",
        "gusto", "factorialhr", "softgarden", "onlyfy"}))
_ID_PARAMS = {"gh_jid", "job", "jobid", "job_id", "requisition",
              "requisitionid", "req", "reqid", "posting", "vacancy",
              "position", "opening", "id"}


def _url_ids(url):
    """Job numbers in a URL's path/query — never its fragment."""
    from urllib.parse import parse_qsl  # noqa: PLC0415

    parts = urlsplit(str(url or ""))
    found = set(re.findall(r"\d{5,}", parts.path))
    for _name, value in parse_qsl(parts.query):
        found |= set(re.findall(r"\d{5,}", value))
    return found


def claim_url_ok(url, form_url, hosts=()):
    """Server-side check of the page claiming a pending form (round-2 C1).

    The agent's own matching is strict; this is the second lock, so a page
    on an unrelated site (another github.io/co.uk/ATS tenant included)
    cannot collect the answers even if it asks with the right app id.
    Allowed: the form's own registrable site, an exact remembered host
    (a later page), the same job number on an ATS host (a board posting
    that led to the employer's system), or an ATS host when the form
    itself is on an ATS. A missing url (an older helper) is not checked
    here; the agent's matching still applies."""
    if not url:
        return True
    here, form = urlsplit(str(url)), urlsplit(str(form_url or ""))
    host = (here.hostname or "").lower()
    if here.scheme not in ("http", "https") or not host:
        return False
    if host in {str(h).lower() for h in hosts if h}:
        return True
    form_host = (form.hostname or "").lower()
    loopback = {"localhost", "127.0.0.1", "::1"}
    if host in loopback and form_host in loopback:
        mine, theirs = _url_ids(url), _url_ids(form_url)
        return not (mine and theirs and not (mine & theirs))
    if form_host and forms.site_of(host) == forms.site_of(form_host):
        # same site is not the same job: a different job number in the
        # path/query of either address refuses the claim
        mine, theirs = _url_ids(url), _url_ids(form_url)
        return not (mine and theirs and not (mine & theirs))
    if any(host == suffix or host.endswith("." + suffix)
           for suffix in _ATS_SUFFIXES):
        if form_host and any(form_host == suffix
                             or form_host.endswith("." + suffix)
                             for suffix in _ATS_SUFFIXES):
            return bool(_url_ids(url) & _url_ids(form_url)) or \
                forms.site_of(host) == forms.site_of(form_host)
        return bool(_url_ids(url) & _url_ids(form_url))
    return False


_tab_claims = {}  # owner tab -> app it first claimed on the posting's own page


def _claimed_tab_ok(app_id, owner, url):
    """A tab that claimed this application on the posting's own page may
    follow it to the employer's ATS (an embedded Greenhouse frame carries
    no job number the posting named). A tab that never claimed it may not:
    the wrong-site claim stays refused."""
    if not owner or _tab_claims.get(str(owner)) != app_id or not url:
        return False
    host = (urlsplit(str(url)).hostname or "").lower()
    return any(host == suffix or host.endswith("." + suffix)
               for suffix in _ATS_SUFFIXES)


def answers(app_id, given, owner=None, url=None):
    """For the helper: the answers and files for a form it found. A form whose
    session was waiting for the candidate's sign-in is resumed here, whenever
    the candidate got through the gate; a form whose tab crashed or reloaded
    resumes the same way. Single-flight by owning tab, so duplicate tabs or
    triggers cannot fill it twice."""
    if not known(given):
        return None
    with _lock:
        slot = _slots.get(app_id)
        if slot and slot["result"] is None and time.time() - slot["at"] < WAIT:
            if not claim_url_ok(url, slot["data"].get("url")) \
                    and not _claimed_tab_ok(app_id, owner, url):
                return None  # not this job's page: answers stay here
            if not _claim_resume(app_id, owner):
                return None
            slot["asked"] = True
            if owner is not None:
                _tab_claims[str(owner)] = app_id
            return slot["data"]
        kept = _signin.get(app_id)
        if kept and time.time() - kept["at"] < SIGNIN_WAIT:
            if not claim_url_ok(url, kept["data"].get("url")) \
                    and not _claimed_tab_ok(app_id, owner, url):
                return None
            if not _claim_resume(app_id, owner):
                return None
            if owner is not None:
                _tab_claims[str(owner)] = app_id
            return kept["data"]
        later = _followed.get(app_id)  # a later page of a form already filled
        if later and time.time() - later["at"] < REMEMBER and not _gone(app_id):
            if not claim_url_ok(url, (later.get("data") or {}).get("url"),
                                later.get("hosts") or ()) \
                    and not _claimed_tab_ok(app_id, owner, url):
                return None
            if not _claim_resume(app_id, owner):
                return None
            if owner is not None:
                _tab_claims[str(owner)] = app_id
            data = dict(later["data"])
            data["allowed_hosts"] = list(later.get("hosts") or [])
            return data
    folder = state.folder()
    session = fillsession.get(folder, app_id)
    if url and session and not claim_url_ok(url, session.get("url")) \
            and not _claimed_tab_ok(app_id, owner, url):
        return None
    if fillsession.claim(folder, app_id, owner=owner, resume=True) is None:
        return None  # no resumable session, or another tab holds it
    if owner is not None:
        _tab_claims[str(owner)] = app_id
    try:
        return payload(app_id)
    except ValueError as error:  # sent meanwhile, or the form is gone: park honestly
        fillsession.transition(folder, app_id, "parked", reason=str(error)[:300])
        return None


def session(app_id, given, owner=None):
    """For the helper watching a gated page: still waiting, and for how long."""
    if not known(given) or not APP_ID.fullmatch(str(app_id)):
        return None
    return fillsession.heartbeat(state.folder(), app_id, owner=owner)


_resuming = threading.Lock()


def _resume_others(host, exclude):
    """One sign-in unblocks every form waiting on the same portal: open them one
    at a time, oldest first, in the background. Single-flight, so a stampede of
    tabs or triggers cannot happen; each form that parks again simply waits."""
    if not host or not _resuming.acquire(blocking=False):
        return
    def work():
        try:
            seen = {exclude}
            while True:
                waiting = [kept for kept in fillsession.waiting(state.folder(), host=host)
                           if kept["app_id"] not in seen]
                if not waiting:
                    return
                for kept in waiting:
                    seen.add(kept["app_id"])
                    try:
                        open_filled(kept["app_id"], caller="walker: resume after sign-in")
                    except ValueError:
                        pass  # parked again with its reason; the next one still goes
        finally:
            _resuming.release()
    threading.Thread(target=work, daemon=True, name="visaly-resume-waiting").start()


def done(app_id, result, given):
    """From the helper: what it filled in."""
    if not known(given) or not isinstance(result, dict):
        return False
    folder = state.folder()
    fingerprint = _key(app_id, result)
    with _lock:
        slot = _slots.get(app_id)
        kept = _signin.get(app_id)
        if slot is not None and slot["result"] is not None:
            # Duplicate report for the opening already answered: the
            # same result again is a harmless retry, a different one
            # is stale and must not overwrite the first.
            return fingerprint == slot.get("done_key")
        live = bool(slot and slot["result"] is None)
        if live and not slot.get("asked"):
            return False  # stale helper: it never picked up this opening
        if live:
            slot["result"] = result
            slot["done_key"] = fingerprint
            _done_seen[app_id] = (fingerprint, None, time.time())
            if slot.get("done"):
                slot["done"].set()  # open_filled wakes at once, not at its next poll
    if not live:
        # A resumed session reporting back. Only a session actually
        # claimed for filling may report: a waiting/done/parked one
        # means this report is a duplicate or from a stale helper,
        # and recording it would overwrite the real outcome.
        current = fillsession.get(folder, app_id)
        if current is not None:
            if kept and result.get("ok") and current["state"] in fillsession.WAITING:
                pass  # the helper waited on the gate page, then filled it
            elif current["state"] not in ("filling", "verifying"):
                seen = _done_seen.get(app_id)
                return bool(seen and seen[0] == fingerprint
                            and time.time() - seen[2] < REMEMBER)
            elif current["state"] in ("filling", "verifying"):
                marker = (current.get("claim_token"), current.get("updated_at"))
                with _lock:
                    seen = _done_seen.get(app_id)
                    if seen and seen[1] == marker:
                        return seen[0] == fingerprint
                    _done_seen[app_id] = (fingerprint, marker, time.time())
        elif not kept and app_id not in _followed:
            return False
        else:
            with _lock:
                seen = _done_seen.get(app_id)
                if seen and seen[0] == fingerprint \
                        and time.time() - seen[2] < REMEMBER:
                    return True
                _done_seen[app_id] = (fingerprint, None, time.time())
        if result.get("ok"):  # filled once the candidate signed in: handed over as usual
            url = (kept or {}).get("data", {}).get("url") or (current or {}).get("url") or ""
            hosts = sorted({h for h in (urlsplit(url).hostname, result.get("host")) if h})
            _handed(lambda handed: handed.update({app_id: {"at": time.time(), "hosts": hosts}}))
            if kept:
                # its later pages are on the site where the form was (never the job board)
                _follow(app_id, kept["data"],
                        [result.get("host") or urlsplit(url).hostname])
            with _lock:
                _signin.pop(app_id, None)
            fillsession.record_result(folder, app_id, result)
            _resume_others((current or {}).get("host") or (hosts[0] if hosts else ""), app_id)
        else:
            fillsession.record_result(folder, app_id, result)
    if result.get("blocked") or result.get("block_kind"):
        from .. import blocks

        kind = result.get("block_kind") or blocks.classify(result.get("why") or "")
        if kind:
            blocks.note_block(state.folder(), f"https://{result.get('host') or ''}/", kind, route="helper")
    elif result.get("ok"):
        from .. import blocks

        blocks.note_success(state.folder(), f"https://{result.get('host') or ''}/", route="helper")
    _remember_consent(result)
    _remember_guided(result)
    _episode_end(app_id, result)
    return True


def survival(app_id, result, given):
    """From the survival watcher (Bit 62): a later step the candidate moved
    to was filled in the page with no fresh fill command, so /done (which
    rightly refuses a second, different result for a finished opening)
    never heard about it and the session/trust check lagged the page.
    This reports that step through the same record_result merge: label
    level only, idempotent (record_result unions filled and drops parked
    once filled), and only for a form Visaly handed over or is filling.
    Nothing here can submit, tick a declaration, or store an answer."""
    if not known(given) or not APP_ID.fullmatch(str(app_id)) \
            or not isinstance(result, dict):
        return False
    folder = state.folder()
    current = fillsession.get(folder, app_id)
    if current is None or current["state"] not in (
            "filling", "verifying", "done", "parked"):
        return False
    with _lock:
        ours = app_id in _slots or app_id in _signin or app_id in _followed \
            or app_id in _handed()
    if not ours and current["state"] not in ("done", "parked"):
        return False  # not a form this helper was handed
    clean = {"ok": True, "survival": True,
             "filled_labels": [str(x)[:300] for x in result.get("filled_labels") or []
                               if isinstance(x, str)][:200],
             "left": [str(x)[:300] for x in result.get("left") or []
                      if isinstance(x, str)][:100],
             "reasons": {str(k)[:300]: str(v)[:300]
                         for k, v in list((result.get("reasons") or {}).items())[:100]}
             if isinstance(result.get("reasons"), dict) else {},
             "host": str(result.get("host") or "")[:120]}
    for name in ("attached", "declarations", "validation", "guided"):
        if isinstance(result.get(name), list):
            clean[name] = result[name][:20]
    if result.get("needs_cv") is not None:
        clean["needs_cv"] = bool(result["needs_cv"])
    if isinstance(result.get("ledger"), dict):
        clean["ledger"] = result["ledger"]
    if isinstance(result.get("inventories"), dict):
        clean["inventories"] = result["inventories"]
    if isinstance(result.get("steps"), dict):
        clean["steps"] = result["steps"]
    if result.get("account_confirmed"):
        clean["account_confirmed"] = True
    fillsession.record_result(folder, app_id, clean)
    _remember_guided(clean)
    return True


def _remember_guided(result):
    """Bit 13 learning: a guided box the candidate filled and Visaly
    verified leaves a structure fingerprint (shape only, no label/value);
    an account the candidate confirmed on a host is remembered there and
    never asked about again. Neither is ever shared."""
    if not isinstance(result, dict):
        return
    try:
        from .. import structure

        folder = state.folder()
        host = str(result.get("host") or "")
        for item in result.get("guided") or []:
            if isinstance(item, dict) and item.get("ok") and item.get("fingerprint"):
                structure.note_kit(folder, str(item["fingerprint"])[:32],
                                   host=host, ok=True)
        if result.get("account_confirmed") and host:
            structure.note_trait(folder, host, "account_confirmed", ok=True)
            structure.note_trait(folder, host, "account_confirmed", ok=True)
    except Exception:  # noqa: BLE001, S110 - memory never stops a fill
        pass


def _remember_consent(result):
    """The banner outcome the helper reached, kept per host (Bit 6) so the
    same consent wall is not fought on every visit."""
    if not isinstance(result, dict):
        return
    try:
        gettoform.remember_consent(state.folder(), result.get("host") or "",
                                   result.get("consent") or "",
                                   result.get("cmp") or "")
    except Exception:  # noqa: BLE001, S110 - memory never stops a fill
        pass


TRACE_KEEP = 2000  # lines of the helper's progress kept (browser/fill-trace.log)
# Stage names the helper may log; anything else is dropped, and the free
# text is redacted server-side whatever fill.js sent: no answer values,
# no quoted strings, no addresses or token shapes in the log.
TRACE_STAGES = {
    "account", "answer", "done", "fill-rest", "fill-rest-done",
    "fill-rest-failed", "final-check", "filled", "left", "ledger",
    "ledger-failed", "mend-refused", "miss", "more", "more-ask",
    "more-read-list", "more-read-list-done", "more-reply", "open",
    "operated", "pick", "pick-none", "refill", "refilled", "shape",
    "shape-above", "shape-box", "shape-failed", "shape-host", "step",
    "survival-reconnected", "survival-refill", "survival-report",
    "survival-route",
    "survival-stop", "timing", "upload", "upload-none",
}


def _trace_clean(more):
    text = hosts.redact(str(more or ""))
    text = re.sub(r'"[^"]*"', '"[redacted]"', text)  # quoted values
    text = re.sub(r"\S+@\S+", "[redacted]", text)  # addresses
    text = re.sub(r"(?i)\b(value|answer|said|chose|typed)\s*[:=]\s*\S+",
                  r"\1=[redacted]", text)
    text = re.sub(r"\b[A-Za-z0-9_+/=-]{24,}\b", "[redacted]", text)
    return " ".join(text.split())[:300]


def trace(body, given):
    """From the helper: how far it got on a page (a stage name and a count, never an answer),
    so a form that stops part-way shows where. Kept in browser/fill-trace.log,
    owner-only, with the stage allowlisted and the text redacted here."""
    if not known(given) or not isinstance(body, dict):
        return False
    stage = _plain(body.get("stage"), 40)
    if stage not in TRACE_STAGES:
        return False
    line = " ".join([state.now()[11:19], _plain(body.get("host"), 60),
                     _plain(body.get("app"), 30), stage,
                     _trace_clean(body.get("more"))])
    path = state.folder() / "browser" / "fill-trace.log"
    with _lock:
        try:
            old = path.read_text("utf-8").splitlines()[-TRACE_KEEP:] if path.is_file() else []
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            path.write_text("\n".join(old + [line]) + "\n", "utf-8")
            try:
                path.chmod(0o600)
            except OSError:
                pass  # Windows ACLs: the folder is the candidate's own
        except OSError:
            return False
    return True


def seen(app_id, url, fields, given, steps=None):
    """From the helper: the questions one step of a form asked, for Visaly's record of forms
    (knowledge.py). Only for a form Visaly opened."""
    if not known(given) or not isinstance(fields, list):
        return False
    app_id = str(app_id)
    with _lock:
        ours = app_id in _slots or app_id in _signin or app_id in _handed()
    if not ours:
        return False
    from .. import formlearn, knowledge  # noqa: PLC0415

    if isinstance(steps, dict):  # the step graph (Bit 7), merged into the session
        try:
            fillsession.record_steps(state.folder(), app_id, steps)
        except Exception:  # noqa: BLE001 - the graph never stops a fill
            pass
    try:  # the step-by-step record: each question's source and outcome, never its answer
        formlearn.record_fields(state.folder(), app_id, url, fields)
    except Exception:  # noqa: BLE001 - the record never stops a form being filled
        pass
    # a later change by the candidate, or a box the operator worked: the record only
    fields = [f for f in fields if isinstance(f, dict) and f.get("outcome") != "changed"]
    try:
        knowledge.record(state.folder(), app_id, url, fields)
    except Exception:  # noqa: BLE001 - the record never stops a form being filled
        return False
    return True


def _episode_end(app_id, result):
    """How filling the form ended, for the step-by-step record (formlearn.finish)."""
    from .. import formlearn  # noqa: PLC0415

    if not isinstance(result, dict):
        return
    if result.get("route"):
        outcome = f"route:{result['route']}"
    elif result.get("blocked"):
        outcome = "blocked"
    elif result.get("signin"):  # a sign-in, robot check, consent or email step first
        outcome = result.get("gate") or "signin"
    elif result.get("ok"):
        outcome = "needs_cv" if result.get("needs_cv") else "filled"
    else:
        outcome = "unfilled"
    try:
        formlearn.finish(state.folder(), app_id, result.get("host"), outcome)
    except Exception:  # noqa: BLE001 - the record never stops a form being filled
        pass


def _handed(change=None):
    """The forms handed to the candidate filled in, and where: app -> {at, hosts}."""
    path = state.folder() / "browser" / "handed.json"
    try:
        kept = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        kept = {}
    kept = {app: entry for app, entry in kept.items() if time.time() - entry["at"] < REMEMBER}
    if change:
        change(kept)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        _write(path, json.dumps(kept))
    return kept


def _record(app_id, said):
    """Mark the application as sent by the candidate."""
    from . import campaign  # noqa: PLC0415 - campaign imports this module's siblings

    with state.db() as connection:
        tracking.record_outcome(connection, state.folder(), app_id, "submitted", None,
                                f"You submitted it in the filled form. The site said: {said}")
        run.event(connection, "submitted", app_id,
                  "You pressed Submit in the filled form; the employer's page confirmed it.")
    campaign.note_sent(app_id)


# Labels whose answers are never kept: codes, passwords and the like.
PRIVATE = re.compile(
    r"code|password|passphrase|passwort|mot de passe|passcode|otp|\bmfa\b|"
    r"verif|captcha|token|ssn|social security|security (answer|question)|"
    r"recovery|backup code|sms|passport|iban|card number|"
    r"declaration|consent|agree to|terms and conditions|talent pool|"
    r"background check|future (opportunities|roles|vacancies)",
    re.IGNORECASE)


def _typed_refused(label, kind=None):
    """A typed answer Visaly must not keep, whoever reports it: a secret, a
    declaration/opt-in, a hidden box, or a never-touch field. The agent
    already refuses these; the server refuses again (round-2 C2/C3/C6)."""
    if str(kind or "").lower() in ("hidden", "password"):
        return True
    return bool(PRIVATE.search(str(label or ""))
                or screening.never_touch(label)
                or screening.declaration_kind(label)
                in ("declaration", "talent_pool"))


def keep_typed(typed, kinds=None):
    """Save what the candidate typed into fields Visaly left empty, for every later form.
    Never codes, passwords or the protected questions (gender, health and the like), never
    long text. Returns how many answers were kept."""
    kept = 0
    for label, value in list((typed or {}).items())[:40] if isinstance(typed, dict) else []:
        label, value = " ".join(str(label).split()), " ".join(str(value).split())
        key = screening.input_key(label)
        how = (kinds or {}).get(label) if isinstance(kinds, dict) else None
        if (not key or not value or len(value) > 600
                or _typed_refused(label, (how or {}).get("kind")
                                  if isinstance(how, dict) else None)
                or screening.sensitive_category(key) or screening.another_person(label)):
            continue
        try:
            how = how if isinstance(how, dict) else {}
            screening.remember(state.folder(), label, value, how.get("kind"), how.get("options"))
            kept += 1
        except ValueError:
            continue
    return kept


_typed = {}  # app -> what the candidate typed in its form, kept only once it is confirmed
_kinds = {}  # app -> {question: {kind, options}} for those answers


def _remember_candidate_words(app_id, values):
    """The candidate's own words on this application, kept with it (Bit 22):
    an answer they typed into a left box, or an edit they made to a box
    Visaly filled, joins the session's answers (and answers.json) at once,
    so a crashed or reloaded tab refills their words, never the stale
    prepared ones. Clearing a box withdraws its answer the same way.
    Returns only what actually changed, so an unchanged prepared answer
    (an AI essay included) is never banked as the candidate's own."""
    folder = state.folder()
    session = fillsession.get(folder, app_id)
    before = dict((session or {}).get("answers") or {})
    by_key = {screening.input_key(label): label for label in before}
    changed, answers = {}, dict(before)
    for label, value in list((values or {}).items())[:40]:
        label = " ".join(str(label).split())[:300]
        value = str(value).strip()[:8000]  # their words, formatting kept
        key = screening.input_key(label)
        if not key or not label or _typed_refused(label):
            continue
        old_label = by_key.get(key)
        old_value = " ".join(str(before.get(old_label) or "").split()) if old_label else ""
        if value == old_value:
            continue
        changed[label] = value
        if old_label and old_label != label:
            answers.pop(old_label, None)
        if value:
            answers[label] = value
        else:
            answers.pop(label, None)
    if not changed:
        return {}
    for held in (_slots, _signin, _followed):  # in-memory copies stay current too
        entry = held.get(str(app_id)) or {}
        data = entry.get("data") if isinstance(entry, dict) else None
        if isinstance(data, dict) and isinstance(data.get("answers"), dict):
            for label, value in changed.items():
                if value:
                    data["answers"][label] = value
                else:
                    data["answers"].pop(label, None)
    if session is not None:
        parked = [item for item in session.get("parked") or []
                  if screening.input_key(item.get("label") or "")
                  not in {screening.input_key(label) for label, value in changed.items() if value}]
        fillsession.merge_answers(folder, app_id, answers, parked)
    path = folder / "applications" / str(app_id) / "answers.json"
    try:
        saved = json.loads(path.read_text("utf-8"))
        kept = dict(saved.get("answers") or {})
        kept_by_key = {screening.input_key(label): label for label in kept}
        for label, value in changed.items():
            old_label = kept_by_key.get(screening.input_key(label))
            if old_label and old_label != label:
                kept.pop(old_label, None)
            if value:
                kept[label] = value
            else:
                kept.pop(label, None)
        saved["answers"] = kept
        _write(path, json.dumps(saved, ensure_ascii=False, indent=1))
    except (OSError, ValueError):
        pass  # no prepared file: the session copy above still rescues resume
    return changed


def typed(app_id, values, given, kinds=None):
    """From the helper: the candidate's answers in fields Visaly left empty,
    and edits they made to fields Visaly filled, as they type, and only for
    a form Visaly handed over. Kept at once with the application (Bit 22)
    and, where the guarded rules allow, for every later form (the latest
    words win), so an answer the candidate gave is never asked again, also
    when Visaly restarts or this application is never sent."""
    if not known(given) or not isinstance(values, dict):
        return False
    with _lock:
        if str(app_id) not in _slots and str(app_id) not in _handed():
            # a resumed session (tab crash/reload) is still Visaly's form
            session = fillsession.get(state.folder(), str(app_id))
            if not session or session["state"] in ("expired",) or _gone(str(app_id)):
                return False
        _typed[str(app_id)] = {str(k)[:300]: str(v)[:8000] for k, v in list(values.items())[:40]}
        if isinstance(kinds, dict):
            _kinds[str(app_id)] = {str(k)[:300]: v for k, v in list(kinds.items())[:40]
                                   if isinstance(v, dict)}
        given_now = dict(_typed[str(app_id)])
    changed = _remember_candidate_words(str(app_id), given_now)
    _keep_typed({label: value for label, value in changed.items() if value})
    return True


def _keep_typed(values):
    """The candidate's own answers, kept where every later form looks for them: what they
    earn now and their equal-opportunity answers with their standing answers, the rest in
    the answer bank."""
    from . import formanswers  # noqa: PLC0415

    known_keys = {field["key"] for field in formanswers.FIELDS}
    for label, value in values.items():
        value = " ".join(str(value).split())
        key = screening.input_key(label)
        if not key or not value or len(value) > 600 or _typed_refused(label) \
                or screening.another_person(label):
            continue  # long text stays with its application, never banked
        category = screening.sensitive_category(key)
        try:
            if category:
                if f"sensitive_answers.{category}" in known_keys:
                    formanswers.save({f"sensitive_answers.{category}": value})
            elif screening.rule_category(key) == "current_salary":
                formanswers.save({"current_salary": value})
            else:
                screening.remember(state.folder(), label, value)
        except (OSError, ValueError):
            continue


def sent(app_id, receipt, url, given, typed=None):
    """From the helper: the employer's page confirmed an application the candidate submitted
    in a form Visaly filled. Checked again here before anything is marked as sent; then the
    answers the candidate typed themselves are kept for later forms."""
    if not known(given):
        return False
    said = " ".join(str(receipt or "").split())[:300]
    host = urlsplit(str(url or "")).hostname or ""
    with _lock:
        entry = _handed().get(str(app_id))
        loopback = {"localhost", "127.0.0.1", "::1"}
        if not entry or not any(re.search(pattern, said, re.I) for pattern in RECEIPTS) or not any(
                host == known_host or forms.site_of(host) == forms.site_of(known_host)
                or (host in loopback and known_host in loopback)
                for known_host in entry["hosts"]):
            return False
        try:
            _record(str(app_id), said)
        except ValueError:
            return False  # already recorded, or no longer an application that can be sent
        _handed(lambda kept: kept.pop(str(app_id), None))
        held = _typed.pop(str(app_id), {})
        kinds = _kinds.pop(str(app_id), {})
    keep_typed({**held, **(typed if isinstance(typed, dict) else {})}, kinds)
    from .. import formlearn  # noqa: PLC0415

    try:
        formlearn.sent(state.folder(), str(app_id))
    except Exception:  # noqa: BLE001 - the record never stops an application being marked sent
        pass
    return True


def _processes():
    """(pid, command line) of every running process."""
    if sys.platform == "win32":
        script = ("Get-CimInstance Win32_Process -Filter \"Name LIKE '%chrom%'\" | "
                  "ForEach-Object { \"$($_.ProcessId) $($_.CommandLine)\" }")
        shell = desktop.powershell()
        if not shell:
            return []
        try:
            listing = subprocess.run(
                desktop.powershell_args(shell, script),  # noqa: S603
                check=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=30, **desktop.quiet_flags()).stdout
        except (OSError, subprocess.SubprocessError):
            return []
    else:
        listing = subprocess.run(["/bin/ps", "-axo", "pid=,command="], check=False,  # noqa: S603
                                 capture_output=True, text=True).stdout
    out = []
    for line in listing.splitlines():
        pid, _, command = line.strip().partition(" ")
        if pid.isdigit():
            out.append((int(pid), command))
    return out


def _main_pid(binary, profile):
    """The process of the browser that owns the windows of this profile."""
    binary, profile = str(binary), str(profile)
    for pid, command in _processes():
        if sys.platform == "win32":  # Windows quotes paths with spaces and ignores case
            command = command.replace('"', "").lower()
            binary, profile = binary.lower(), profile.lower()
        if not command.startswith(binary) or " --type=" in command:
            continue
        if f"--user-data-dir={profile} " in command + " ":
            return pid
    return None


def _front(binary, profile):
    """Bring that browser in front of the candidate. A window nobody can see draws its page
    slowly or not at all."""
    pid = _main_pid(binary, profile)
    if not pid:
        return
    if sys.platform == "win32":
        shell = desktop.powershell()
        if not shell:
            return
        subprocess.run(  # noqa: S603
            desktop.powershell_args(
                shell,
                f"(New-Object -ComObject WScript.Shell).AppActivate({int(pid)}) | Out-Null"),
            check=False, timeout=15, **QUIET, **desktop.quiet_flags())
    elif sys.platform == "darwin":
        subprocess.run(  # noqa: S603
            ["/usr/bin/osascript", "-l", "JavaScript", "-e",
             "ObjC.import('AppKit'); $.NSRunningApplication"
             f".runningApplicationWithProcessIdentifier({pid}).activateWithOptions(3)"],
            check=False, timeout=15, **QUIET)


def browser_args(own, folder, url):
    # A window that is covered, or on another desktop, keeps drawing its pages and running
    # them at full pace. Without these a hidden window draws so slowly that the form is not
    # there to fill, and its timers wait up to a minute each, so filling one step takes half
    # an hour.
    return [f"--user-data-dir={own}", f"--load-extension={folder}",
            "--disable-backgrounding-occluded-windows", "--disable-background-timer-throttling",
            "--disable-renderer-backgrounding",
            "--no-first-run", "--no-default-browser-check", url]


def launch(home, url, folder, caller="walker: open filled form"):
    """Open the posting in Visaly's browser. Only ever from an
    explicit form-fill action (open_filled) — never setup, polling
    or the extension guide. Single-flight: a repeat for the same
    form inside the cooldown opens nothing."""
    import hashlib
    from .. import extension_place as _ep
    key = "walker:" + hashlib.sha256(str(url).encode()).hexdigest()[:16]
    try:
        _folder = state.folder()
    except Exception:
        _folder = None
    allowed, _why = _ep.claim_browser_open(
        _folder, caller, key, cooldown=15)
    if not allowed:
        return False
    binary, own = browser_binary(), profile()
    own.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:  # evidence: every browser launch, with who asked for it
        from .. import extension_place  # noqa: PLC0415

        extension_place.record_launch(
            state.folder(), caller, browser_args(own, folder, url),
            url=url, profile_directory=own.name)
    except Exception:  # noqa: BLE001 - the record never blocks the form
        pass
    if sys.platform == "darwin":
        # opened the way a person opens an app, so a new window comes to the front; when this
        # browser is already open it only gains a tab
        subprocess.run(["/usr/bin/open", "-na", str(binary.parents[2]), "--args",  # noqa: S603
                        *browser_args(own, folder, url)], check=False, **QUIET)
    else:
        # started on its own, so it stays open when Visaly stops; when this browser is already
        # open with the same profile, it passes the page to that window and exits
        detached = ({"creationflags": 0x00000008 | 0x00000200}  # DETACHED, NEW_PROCESS_GROUP
                    if sys.platform == "win32" else {"start_new_session": True})
        subprocess.Popen([str(binary), *browser_args(own, folder, url)],  # noqa: S603
                         close_fds=True, **QUIET, **detached)
    # bring it to the front as soon as its process is there, not after a
    # fixed two seconds (the cap stays, for a browser still starting)
    for _ in range(40):
        try:
            if _main_pid(binary, own):
                break
        except Exception:  # noqa: BLE001 - cannot list processes: just go on
            break
        time.sleep(0.05)
    _front(binary, own)
    return True


def close_hint():
    """How the candidate closes Visaly's browser on this computer."""
    if sys.platform == "darwin":
        return "click it, then press ⌘Q"
    return "close all its windows"


def tidy():
    """Remove browser folders Visaly no longer uses, once no browser has them open: the
    windows before Visaly's browser had one lasting profile (2026-12-13), the Chrome helper
    and the program-driven tabs window."""
    root, binary = state.folder() / "browser", browser_binary()
    old = [root / "filled-forms", root / "ready-tabs", *root.glob("visaly-window-*")]
    if not _main_pid(binary, profile()):  # the helpers of earlier builds, once nothing runs them
        today = f"{FOLDERS['window']}-{build_of('window')}"
        shutil.rmtree(root / "filler", ignore_errors=True)
        for folder in root.glob(f"{FOLDERS['window']}-*"):
            if folder.name != today:
                shutil.rmtree(folder, ignore_errors=True)
    for folder in old:
        if folder.is_dir() and not _main_pid(binary, folder):
            shutil.rmtree(folder, ignore_errors=True)
    if not (root / "filled-forms").exists():
        shutil.rmtree(root / "form-helper", ignore_errors=True)
        (root / "form-helper.token").unlink(missing_ok=True)
    shutil.rmtree(root / "visaly-chrome-helper", ignore_errors=True)
    (root / "chrome-helper.seen").unlink(missing_ok=True)


def eures_message(how):
    """What to do for a EURES posting that names no web page to apply on."""
    if how.get("emails"):
        return (f"This job is applied for by email, not on a form: send your CV and cover letter "
                f"to {', '.join(how['emails'][:2])}. EURES says: {how.get('text') or 'no more'}")
    return ("EURES only lists this job and names no form to fill. How to apply, as the "
            f"posting says: {how.get('text') or 'not stated. Open the posting on EURES to see.'}")


def open_filled(app_id, say=lambda text: None,
                caller="walker: open filled form"):
    """Open the form in a plain browser whose helper fills it in. Returns what the helper
    did. No program drives the browser: nothing here can press Submit."""
    with _lock:
        if app_id in _opening:
            raise ValueError(
                "This form is already opening in Visaly's browser. "
                "Look at that window; Visaly will not open it twice.")
        _opening.add(app_id)
    try:
        return _open_filled(app_id, say, caller)
    finally:
        with _lock:
            _opening.discard(app_id)


def _open_filled(app_id, say, caller):
    data = payload(app_id)
    fillsession.start(state.folder(), app_id, data["url"], answers=data.get("answers"),
                      portal=data.get("platform") or "")
    fillsession.transition(state.folder(), app_id, "filling")
    # Real Chrome first: when the packaged extension is ready in the
    # candidate's chosen profile, the form opens there. Visaly's own
    # browser (walker) is only an explicit, announced fallback.
    from .. import extension_place as _ep
    _ext = _ep.status(state.folder())
    _route = _ep.route_decision(state.folder(), _ext)
    home = _route["home"]
    name = (f"your Chrome ({_ext['chosen_profile']['name']} profile)"
            if home == "extension" else "Visaly's browser")
    say(_route["reason"])  # the routing decision, visible, never silent
    try:
        folder, build = helper(home) if home == "window" else (None, None)
        try:
            tidy()
        except (OSError, ValueError):
            pass
        if home == "window" and _main_pid(browser_binary(), profile()):
            try:
                running = _started_with().read_text("utf-8").strip()
            except OSError:
                running = ""
            if running != build:  # it still runs the helper from before an update
                raise ValueError(
                    f"Visaly was updated. Close Visaly's browser once ({close_hint()}) "
                    "and press Open the filled form again. Your sign-ins there are kept.")
        elif home == "window":
            _write(_started_with(), build)
    except Exception as error:
        # Nothing opened: park honestly instead of leaving the session
        # claiming "filling" with no browser and no lease to lapse.
        fillsession.transition(state.folder(), app_id, "parked",
                               reason=str(error)[:300])
        raise
    my_slot = {"data": data, "at": time.time(), "result": None, "home": home,
               "done": threading.Event()}
    with _lock:
        _slots[app_id] = my_slot
    say(f"Opening the employer's form in {name}")
    started, again = time.time(), False
    try:
        _opened = (_ep.open_url(state.folder(), data["url"], caller=caller).get("opened")
                   if home == "extension" else launch(home, data["url"], folder, caller=caller))
        if _opened is False:
            fillsession.transition(
                state.folder(), app_id, "parked",
                reason="The form window was already opening, so Visaly "
                       "did not open it again.")
            raise ValueError(
                "This form was already opening in Visaly's browser, so "
                "Visaly did not open it again. Look at that window, or "
                "press Open the filled form once more in a moment.")
        while True:
            slot = dict(my_slot)
            result = slot["result"]
            if result is not None:
                break
            waited = time.time() - started
            if waited > 20 and not slot.get("asked") and not again:
                # nobody picked the page up: a browser that has just started (or updated its
                # helper) can miss its first page. Open it once more; it is filled there.
                again = True
                if home == "extension":
                    _ep.open_url(state.folder(), data["url"], caller="retry, form not picked up")
                else:
                    launch(home, data["url"], folder,
                           caller="walker: retry, form not picked up")
            if _stale.get(home, 0) > started and waited > 4:
                raise ValueError(
                    f"Visaly was updated. Close Visaly's browser once ({close_hint()}) "
                    "and press Open the filled form again. Your sign-ins there are kept.")
            if waited > WAIT:
                raise ValueError(
                    f"The form is open in {name}, but it was not filled in within two "
                    "minutes. Keep that window in front where you can see it, and press "
                    "Open the filled form once more.")
            say("Filling in the form and attaching your CV" if waited < 25 else
                f"Waiting for the form in {name}. If you cannot see it, click that window")
            slot_done = slot.get("done")
            if slot_done:
                slot_done.wait(1)  # woken by the helper's report itself
            else:
                time.sleep(1)
    finally:
        with _lock:
            if _slots.get(app_id) is my_slot:
                _slots.pop(app_id, None)
    if result.get("signin"):
        with _lock:  # the helper fills it there once the candidate has signed in
            _signin[app_id] = {"at": time.time(), "data": data}
        kind = result.get("gate_kind") or (
            result.get("gate") if result.get("gate") in fillsession.REASONS else "signin")
        # durable from here: however long the candidate takes, the session waits
        fillsession.wait_for_candidate(state.folder(), app_id, kind, url=data["url"])
        raise ValueError(fillsession.REASONS[kind])
    if result.get("blocked") or result.get("block_kind"):
        from .. import blocks

        kind = result.get("block_kind") or blocks.classify(result.get("why") or "")
        if kind:
            blocks.note_block(state.folder(), data["url"], kind, route="helper")
    elif result.get("ok"):
        from .. import blocks

        blocks.note_success(state.folder(), data["url"], route="helper")
    _remember_consent(result)
    opened = result.get("opened") if isinstance(result.get("opened"), dict) else {}
    if opened.get("label"):  # the button that opened the form: tried first here from now on
        forms.remember_start(state.folder(), urlsplit(data["url"]).hostname, _plain(opened["label"], 120),
                             taught=bool(opened.get("ai")))
    if result.get("route") == "expired":
        # the employer's page says the job is no longer open: decline it so it
        # is never tried again (undoable; a sent job cannot be declined)
        from . import decline  # noqa: PLC0415

        try:
            decline.decline(app_id, "expired", "the employer's page said the job has closed")
        except ValueError:
            pass
    if not result.get("ok"):
        fillsession.record_result(state.folder(), app_id, result)
        raise ValueError(result.get("why") or "The form could not be filled in.")
    hosts = sorted({host for host in (urlsplit(data["url"]).hostname, result.get("host")) if host})
    fillsession.record_result(state.folder(), app_id, result)
    with _lock:  # from now the helper may report the employer's confirmation for this form
        _handed(lambda kept: kept.update({app_id: {"at": time.time(), "hosts": hosts}}))
        # its later pages are on the site where the form was (never the job board it came from)
        _follow(app_id, data, [result.get("host") or urlsplit(data["url"]).hostname])
    _resume_others((urlsplit(data["url"]).hostname or "").lower(), app_id)
    if home == "window":
        _front(browser_binary(), profile())
    return {**result, "home": home, "route_reason": _route["reason"],
            "route_diagnostic": _route["diagnostic"]}
