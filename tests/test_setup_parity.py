"""Bit 32: Mac and Windows set-up are equal — same steps, own words."""
import tempfile, unittest
from pathlib import Path
from ja import setupguide

ROOT = Path(__file__).resolve().parents[1]

class SetupParityTests(unittest.TestCase):
    def test_same_steps_own_words(self):
        guides = {}
        for system in ("mac", "windows"):
            with tempfile.TemporaryDirectory() as td:
                guides[system] = setupguide.guide(Path(td), facts={"system": system})
        self.assertEqual([s["key"] for s in guides["mac"]["steps"]],
                         [s["key"] for s in guides["windows"]["steps"]])
        mac = {s["key"]: s for s in guides["mac"]["steps"]}
        win = {s["key"]: s for s in guides["windows"]["steps"]}
        self.assertIn("Mac", " ".join(mac["install"]["manual"]))
        self.assertIn("Windows", " ".join(win["install"]["manual"]))
        self.assertIn("Run anyway", win["install"]["permission"])
        self.assertIn("desktop", " ".join(win["app"]["manual"]))
        for steps in (mac, win):
            self.assertIn("Allow", steps["extension"]["permission"])
            self.assertLessEqual(len(steps["install"]["manual"]), 3)

    def test_chrome_found_where_each_computer_puts_it(self):
        self.assertTrue(setupguide.chrome_ready(
            "mac", exists=lambda p: "Applications/Google Chrome.app" in p))
        self.assertTrue(setupguide.chrome_ready(
            "windows", exists=lambda p: p.endswith(r"Chrome\Application\chrome.exe")))
        self.assertIn("Mac", setupguide.failure_prompt("install", system="mac"))
        self.assertIn("Windows", setupguide.failure_prompt("install", system="windows"))

    def test_simple_docs_mirror_each_other(self):
        docs = {}
        for name in ("SETUP-MAC", "SETUP-WINDOWS"):
            docs[name] = (ROOT / f"docs/{name}.md").read_text("utf-8")
        headings = lambda t: [l.split(". ", 1)[-1] for l in t.splitlines()
                              if l.startswith("## ")]
        self.assertEqual(headings(docs["SETUP-MAC"]), headings(docs["SETUP-WINDOWS"]))
        for text in docs.values():
            for needle in ["click Yes", "Allow", "Ready", "never",
                           "Claude Code or Codex", "job-apply-data"]:
                self.assertIn(needle, text)
        self.assertIn("SETUP-MAC", (ROOT / "docs/INSTALL.md").read_text("utf-8"))
        self.assertIn("SETUP-WINDOWS", (ROOT / "docs/INSTALL.md").read_text("utf-8"))

    def test_installers_and_ci_cover_both(self):
        sh = (ROOT / "install.sh").read_text("utf-8")
        ps = (ROOT / "install.ps1").read_text("utf-8")
        for needle in [".venv", "playwright install chromium", "doctor",
                       "job-apply-data", "skills/rolecraft", "writer_check"]:
            self.assertIn(needle, sh)
        for needle in [".venv", "playwright install chromium", "doctor",
                       "job-apply-data", "skills\\rolecraft", "writer_check"]:
            self.assertIn(needle, ps)
        ci = (ROOT / ".github/workflows/checks.yml").read_text("utf-8")
        for needle in ["windows-latest", "macos-latest", "install.ps1", "install.sh"]:
            self.assertIn(needle, ci)

if __name__ == "__main__":
    unittest.main()
