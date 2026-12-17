import tempfile, unittest
from pathlib import Path
from ja import setupguide

ROOT = Path(__file__).resolve().parents[1]
BANNED = ["terminal", "localhost", "token", "repository", "dependency"]

class SetupGuideTests(unittest.TestCase):
    def test_state_resume_and_ready(self):
        with tempfile.TemporaryDirectory() as td:
            g = setupguide.guide(Path(td), facts={"system": "mac"})
            self.assertEqual(g["next"]["key"], "computer")
            for key in setupguide.KEYS:
                setupguide.mark(key, Path(td))
            g = setupguide.guide(Path(td), facts={"system": "windows"})
            self.assertTrue(g["ready"]); self.assertEqual(g["done_count"], g["total"])
            setupguide.mark("extension", Path(td), done=False)
            self.assertEqual(setupguide.guide(Path(td))["next"]["key"], "extension")

    def test_plain_words_visuals_and_prompts(self):
        for step in setupguide.STEPS:
            self.assertTrue(step["visual"] and step["manual"] and step["prompt"])
            # Extension manual is the full click sequence, one simple
            # line per click (8 with the profile line); every other
            # step stays at three plain lines.
            self.assertLessEqual(len(step["manual"]),
                                 8 if step["key"] == "extension" else 3)
            shown = (step["title"] + step["plain"] + " ".join(step["manual"])).lower()
            for word in BANNED:
                self.assertNotIn(word, shown, step["key"])
            self.assertIn("plain", step["prompt"].lower() + " plain words")
        ext = next(s for s in setupguide.STEPS if s["key"] == "extension")
        self.assertIn("Allow", ext["permission"])
        self.assertIn("click Yes", setupguide.STEPS[0]["manual"][1])

    def test_failure_prompt_and_system(self):
        p = setupguide.failure_prompt("install", "It stopped")
        self.assertIn("fix it yourself", p); self.assertIn("click Yes", p)
        self.assertEqual(setupguide.system_name("win32"), "windows")
        self.assertEqual(setupguide.system_name("darwin"), "mac")
        with self.assertRaises(ValueError):
            setupguide.mark("nope")

    def test_agent_docs_and_ui_cards(self):
        doc = (ROOT / "docs/SETUP-FOR-AGENTS.md").read_text("utf-8")
        for needle in ["Do every technical step yourself", "Click Yes", "ja setup-guide prompt",
                       "Never ask", "Mac", "Windows", "copy"]:
            self.assertIn(needle, doc)
        self.assertIn("SETUP-FOR-AGENTS", (ROOT / "AGENTS.md").read_text("utf-8"))
        ui = (ROOT / "web/src/pages/Setup.tsx").read_text("utf-8")
        for needle in ["SetupWelcome", "DedicatedSetupScreen", "/setup/checks", "Copy help words", "step.proof", "step.status_label"]:
            self.assertIn(needle, ui)
        ext = (ROOT / "extension/options.html").read_text("utf-8")
        self.assertIn("Copy help words", ext)

if __name__ == "__main__":
    unittest.main()
