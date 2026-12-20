"""Super-simple wording contract for the extension guide.

The person reading the guide is not technical. Guide words must say
exactly what to click, in the same words everywhere, with no jargon:
no path / clipboard / stage / verify / pairing / diagnostics /
home folder / profile directory, and no explaining "unpacked".
Technical detail may live only in the help-report/log content and
docs for agents, which this contract deliberately does not scan.

The code direction is pinned too: the Visaly app shows the code
here on its screen, in the highlighted box labelled "Your code —
from the Visaly app", with a Copy button beside it; the person
pastes it in the extension page Chrome opened for them. Vague
phrases are banned: no "new Visaly page", and no "Visaly shows
you" without "app" and "here on this screen".
"""
import importlib.util
import json
import re
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from ja import extension_place, setupchecks, setupguide

ROOT = Path(__file__).resolve().parents[1]
TITLE = "Copy the code from the Visaly app. Paste it in the extension."
LINES = ("The Visaly app shows you a code here on this screen.",
         "The code is in the box below.",
         "Click “Copy the code”.",
         "Go to the extension page. Chrome opened it for you.",
         "Paste the code in the box there. Click “Check and save code”.")
FLOW = " ".join(LINES)
VAGUE = re.compile(r"new Visaly page|(?<!app )Visaly shows you(?! a code here)")
BANNED = re.compile(
    r"\b(path|clipboard|stage|staged|verify|verified|pairing|paired|"
    r"diagnostics|directory)\b|home folder|not an upload|"
    r"profile directory", re.I)


def load_place():
    spec = importlib.util.spec_from_file_location(
        "place_extension_words", ROOT / "scripts" / "place_extension.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def flat(text):
    return re.sub(r"\s+", " ", text)


class SimpleWords(unittest.TestCase):
    def assert_simple(self, text, where):
        found = BANNED.search(text)
        self.assertIsNone(found, f"{where}: jargon {found and found.group(0)!r} in {text[:160]!r}")
        vague = VAGUE.search(text)
        self.assertIsNone(vague, f"{where}: vague {vague and vague.group(0)!r} in {text[:160]!r}")

    def test_setup_guide_words(self):
        for system in ("mac", "windows", "other"):
            guide = setupguide.guide(facts={"system": system})
            for step in guide["steps"]:
                shown = " ".join([step["title"], step["plain"],
                                  step.get("permission") or "",
                                  *step["manual"]])
                self.assert_simple(shown, f"setupguide {system}/{step['key']}")
            ext = next(s for s in guide["steps"] if s["key"] == "extension")
            manual = " ".join(ext["manual"])
            for line in ("Click “Get the folder ready”. Visaly makes a "
                         "folder in your Downloads. It is named "
                         "Visaly-extension.",
                         "✓ Your folder is ready.",
                         "Click “Open Manage extensions in my Chrome”.",
                         "Turn ON “Developer mode”. Top right corner.",
                         "Click “Load unpacked”. Top left. A window opens.",
                         "Click Downloads on the left. Pick the folder named Visaly-extension.",
                         FLOW.replace("Click Save.",
                                      "Click “Check and save code”."),
                         "Click “Allow Visaly on employer sites”. "
                         "Then click Allow."):
                self.assertIn(line, manual, system)
            self.assertIn("Select” one time" if system == "mac"
                          else "Select Folder” one time", manual)
            self.assertIn("Cmd+Shift+G, then Cmd+V, then Return"
                          if system == "mac" else
                          "Ctrl+V in the bottom box, then Enter", manual)
            self.assert_simple(ext["prompt"], "setupguide prompt")
            self.assertIn("the Visaly app shows me a code here on its screen",
                      ext["prompt"])
            self.assertIn("extension page Chrome opened for me",
                          ext["prompt"])

    def test_setup_checks_proof_words(self):
        base = {
            "checked_at": "2026-12-17T12:00:00+00:00", "system": "windows",
            "os": "Windows 11", "python": "3.12.1", "python_ready": True,
            "chrome": {"found": True, "answered": True, "version": "140"},
            "writers": {"claude": {"label": "Claude Code", "found": True,
                                   "answered": True, "version": "2",
                                   "signed_in": True, "linked": True},
                        "codex": {"label": "Codex", "found": False,
                                  "answered": False, "version": "",
                                  "signed_in": False, "linked": False}},
            "local_writer": {"state": "needs_app"}, "writer_linked": True,
            "app_answering": True,
            "form_database": {"shipped_version": 1, "shipped_entries": 1,
                              "installed_version": 1, "opted_out": False},
            "profile": {"started": True, "done": True, "steps": {}},
        }
        for ext in (
                {"installed": True, "paired": True, "folder_ready": True,
                 "seen": {"at": "2026-12-17T11:59:00Z", "permission": {"state": "granted"}}},
                {"installed": False, "paired": False, "folder_ready": False,
                 "seen": {}}):
            view = setupchecks.derive({**base, "extension": ext})
            for step in view["steps"]:
                shown = " ".join([step["title"], *step["proof"],
                                  step.get("action") or ""])
                self.assert_simple(shown, f"setupchecks {step['key']}")
            proof = " ".join(next(s for s in view["steps"]
                                  if s["key"] == "extension")["proof"])
            if ext["installed"]:
                self.assertIn("✓ Done. Your folder is ready.", proof)
                self.assertIn("✓ Done. Visaly is in Chrome.", proof)
                self.assertIn("✓ Done. Visaly can work on employer sites (secure sites).",
                              proof)
            else:
                self.assertIn("Click “Get the folder ready”", proof)

    def test_script_and_portal_steps_words(self):
        place = load_place()
        for system, select, help_line in (
                ("windows", "Select Folder",
                 "Can't see it? Press Ctrl+V in the bottom box, then Enter."),
                ("mac", "Select",
                 "Can't see it? Press Cmd+Shift+G, then Cmd+V, then Return."),
                ("other", "Select Folder",
                 "Can't see it? Press Ctrl+V in the bottom box, then Enter.")):
            words = flat("\n".join(place.steps(
                Path("/x/Visaly-extension"), True, system, "Work")))
            self.assert_simple(words, f"place steps {system}")
            for line in ("1. Click “Get the folder ready”.",
                         "✓ Your folder is ready.",
                         "2. Click “Open Manage extensions in my Chrome”.",
                         "3. Turn ON “Developer mode”. Top right corner.",
                         "4. Click “Load unpacked”. Top left. A window opens.",
                         "5. Click Downloads on the left. Pick the folder named Visaly-extension.",
                         f"Click “{select}” one time.", help_line,
                         "6. Copy the code from the Visaly app. Paste it in",
                         "the extension.", *LINES,
                         "7. Click “Allow Visaly on employer sites”. "
                         "Then click Allow."):
                self.assertIn(line, words, system)
            steps = extension_place._steps(system, "/x/Visaly-extension", True)
            joined = " ".join(steps)
            self.assert_simple(joined, f"extension_place steps {system}")
            self.assertIn(FLOW, joined)
            self.assertIn("✓ Your folder is ready.", joined)

    def test_store_steps_words(self):
        good = "https://chromewebstore.google.com/detail/visaly/" + "b" * 32
        with mock.patch.dict("os.environ",
                             {"VISALY_EXTENSION_STORE_URL": good}), \
                mock.patch.object(extension_place, "_helper") as helper:
            helper.return_value.find_chrome.return_value = "/chrome"
            result = extension_place.prepare(Path("/tmp"))
        joined = " ".join(result["steps"])
        self.assert_simple(joined, "store steps")
        self.assertIn(FLOW, joined)

    def test_portal_guide_words(self):
        ui = (ROOT / "web/src/components/ExtensionInstall.tsx").read_text("utf-8")
        for line in ("Click “Get the folder ready”",
                     "Visaly makes a folder in your Downloads. It is named Visaly-extension.",
                     "✓ Your folder is ready.",
                     "Show me the folder",
                     "Pick your Chrome profile",
                     "Open Manage extensions in my Chrome", "Copy chrome://extensions",
                     "Turn ON “Developer mode”", "Top right corner.",
                     "✓ Done. Developer mode is ON.",
                     "Click “Load unpacked”", "Top left. A window opens.",
                     "Pick the folder named Visaly-extension",
                     "one time.",
                     "Can't see it? Press Ctrl+V in the bottom box, then Enter.",
                     "Can't see it? Press Cmd+Shift+G, then Cmd+V, then Return.",
                     "✓ Done. Chrome added Visaly.",
                     TITLE, *[line.replace("Click Save.", "Click “Check and save code”.") for line in LINES],
                     "Copy the code", "Show my code",
                     "Your code — from the Visaly app",
                     "ring-2 ring-teal-500",
                     "Visaly app", "Extension page in Chrome",
                     "PICTURE — code in the Visaly app → box in the extension page",
                     "Paste the code from the Visaly app here",
                     "Click “Allow Visaly on employer sites”",
                     "Then click Allow.",
                     "✓ Done. Visaly can work on employer sites (secure sites).",
                     "Copy help report"):
            self.assertIn(line, ui)
        # User-facing phrases only; internal API field names
        # (placed.pairing, data.diagnostics, navigator.clipboard)
        # are code, not words the person reads.
        for banned in ("pairing code", "Pairing code", "Pair with Visaly",
                       "Path copied", "path copied", "Copy folder path",
                       "Copy diagnostics", "diagnostics for help",
                       "home folder", "Not an upload", "not an upload",
                       "Folder ready:", "Prepare again",
                       "Choose your Chrome profile",
                       "Choose the folder", "extension directory",
                       "new Visaly page", "Visaly screen", "Chrome page",
                       "Paste the code from Visaly here",
                       "Save and test"):
            self.assertNotIn(banned, ui)

    def test_extension_pages_words(self):
        options = (ROOT / "extension/options.html").read_text("utf-8")
        popup = (ROOT / "extension/popup.html").read_text("utf-8")
        for line in ("Paste the code from the Visaly app here",
                     "The code is in the Visaly app, on the ‘Add Visaly to Chrome’",
                     "screen. Copy it there. Paste it here.",
                     ">Check and save code</button>",
                     "Allow Visaly on employer sites",
                     "Then click Allow."):
            self.assertIn(line, options)
        self.assertIn("Allow Visaly on employer sites", popup)
        self.assertIn("Code and Allow…", popup)
        for page in (options, popup):
            visible = re.sub(r"<[^>]+>", " ", page)
            self.assert_simple(visible, "extension page")

    def test_extension_label_words_in_node(self):
        script = """
globalThis.self = globalThis;
require(process.argv[1]);
const core = globalThis.VisalyExtCore;
const out = [];
for (const input of [{https:true,tabs:true},{https:true},{tabs:true},
    {everGranted:true},{declined:true},{}]) {
  const p = core.permissionState(input); out.push(p.label, p.detail);
}
for (const input of [{paired:false},{paired:true,status:200},
    {paired:true,status:401},{paired:true,status:0}]) {
  out.push(core.serverState(input).label);
}
for (const msg of ["chrome://extensions", "missing host permission",
    "no frame", "content security policy", "boom"]) {
  out.push(core.classifyInjectError(msg).plain);
}
console.log(JSON.stringify(out));
"""
        done = subprocess.run(
            ["node", "-e", script, str(ROOT / "extension/core.js")],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        for label in json.loads(done.stdout):
            self.assert_simple(label, "core label")
        labels = " ".join(json.loads(done.stdout))
        self.assertIn("The code is in the Visaly app, on the "
                      "‘Add Visaly to Chrome’ screen. Copy it there. "
                      "Paste it here.", labels)
        self.assertIn("✓ Done. Visaly can work on employer sites (secure sites).", labels)

    def test_docs_and_fix_script_words(self):
        for name, select in (("SETUP-MAC", "Select"),
                             ("SETUP-WINDOWS", "Select Folder")):
            doc = (ROOT / f"docs/{name}.md").read_text("utf-8")
            section = flat(doc[doc.index("## 4. Add Visaly to Chrome"):
                               doc.index("## 5. Final check")])
            self.assert_simple(section, name)
            for line in ("1. Click “Get the folder ready”.",
                         "It is named Visaly-extension.",
                         "✓ Your folder is ready.",
                         "3. Turn ON “Developer mode”. Top right corner.",
                         "4. Click “Load unpacked”. Top left. A window opens.",
                         "5. Click Downloads on the left. Pick the folder named Visaly-extension.",
                         f"Click “{select}” one", FLOW,
                         "7. Click “Allow Visaly on employer sites”. "
                         "Then click Allow."):
                self.assertIn(line, section, name)
        cmd = (ROOT / "Fix and Start Visaly.cmd").read_text("utf-8")
        # Only the quoted words the person reads, not PowerShell code.
        quoted = []
        for line in cmd.splitlines():
            if re.search(r"\b(Say|Fail|Write-Host)\b", line):
                quoted += [a or b for a, b in
                           re.findall(r"'([^']*)'|\"([^\"]*)\"", line)]
        said = "\n".join(quoted)
        said = re.sub(r"\$\([^)]*\)", "", said)  # code inside the words
        self.assert_simple(said, "Fix and Start output")
        self.assertIn("Writing the help report", said)
        self.assertIn("Visaly is in Chrome:", cmd)
        self.assertIn("Code worked:", cmd)


if __name__ == "__main__":
    unittest.main()
