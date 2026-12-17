"""Bit 24: downloads/print, clipboard and autofill conflicts.

Copies are captured safely or parked plainly; executables never land;
a paste is the candidate's answer; browser autofill is unknown
provenance and wins conflicts; credential overlays are never touched.
"""

import os
import tempfile
import unittest
from pathlib import Path

from ja import downloads, forms, trustcheck

ROOT = Path(__file__).resolve().parents[1]
PDF = b"%PDF-1.4 fictional confirmation\n%%EOF\n"


class DownloadSafetyTests(unittest.TestCase):
    def test_executables_and_unknown_types_refused(self):
        for name in ("setup.exe", "offer.zip", "letter.html",
                     "run.sh", "copy.xyz"):
            ok, reason = downloads.decide(name)
            self.assertFalse(ok, name)
            self.assertIn("not", reason)

    def test_size_cap_and_type_mismatch_park(self):
        self.assertFalse(downloads.decide(
            "copy.pdf", size=downloads.MAX_BYTES + 1)[0])
        self.assertFalse(downloads.decide(
            "copy.pdf", content_type="application/zip")[0])
        self.assertTrue(downloads.decide(
            "copy.pdf", size=100, content_type="application/pdf")[0])

    def test_safe_filename_cannot_escape(self):
        name = downloads.safe_filename("../../etc/passwd.pdf")
        self.assertNotIn("/", name)
        self.assertNotIn("..", name)
        self.assertNotEqual(downloads.safe_filename("CON.pdf").lower(),
                            "con.pdf")
        self.assertTrue(downloads.safe_filename(
            "", kind="offer", company="Northwind Ltd",
            title="Designer").startswith("Offer letter"))

    def test_save_keeps_copy_owner_only_and_never_overwrites(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = downloads.save(tmp, PDF, "confirmation.pdf",
                                    kind="confirmation")
            kept = Path(record["file"])
            self.assertEqual(kept.parent.name, "documents")
            self.assertEqual(kept.read_bytes(), PDF)
            if os.name != "nt":
                self.assertEqual(kept.stat().st_mode & 0o777, 0o600)
            again = downloads.save(tmp, PDF, "confirmation.pdf")
            self.assertTrue(again["already"])
            other = downloads.save(tmp, PDF + b"more", "confirmation.pdf")
            self.assertNotEqual(other["name"], record["name"])
            self.assertEqual(kept.read_bytes(), PDF)  # untouched

    def test_magic_mismatch_and_missing_park_plainly(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "not really"):
                downloads.save(tmp, b"MZ executable bytes", "copy.pdf")
            with self.assertRaisesRegex(ValueError, "did not arrive"):
                downloads.save(tmp, None, "copy.pdf")
            with self.assertRaisesRegex(ValueError, "did not arrive"):
                downloads.save_file(tmp, Path(tmp) / "gone.pdf")

    def test_print_copy_saved_as_pdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = downloads.print_copy(tmp, PDF, company="Northwind",
                                          title="Designer")
            self.assertTrue(record["name"].endswith(".pdf"))
            self.assertIn("Review copy", record["name"])

    def test_download_controls_classified(self):
        self.assertTrue(downloads.is_download_control(
            "Download confirmation"))
        self.assertTrue(downloads.is_download_control("Print"))
        self.assertFalse(downloads.is_download_control("Submit application"))
        self.assertFalse(downloads.is_download_control("Sign in"))
        self.assertEqual(downloads.kind_of("Download offer letter"), "offer")
        self.assertEqual(downloads.kind_of("Print"), "review-copy")


class ClipboardAutofillTests(unittest.TestCase):
    def test_copy_summary_built_never_clipboard_and_no_secrets(self):
        text = downloads.copy_summary(
            {"Email": "alex@example.com", "Password": "hunter2",
             "One-time code": "123456", "Why us?": "Reasons"},
            company="Northwind", title="Designer")
        self.assertIn("alex@example.com", text)
        self.assertNotIn("hunter2", text)
        self.assertNotIn("123456", text)

    def test_prefilled_wins_conflict_flagged(self):
        kept, conflicts = downloads.reconcile_prefilled(
            {"Email": "planned@example.com", "City": "Leeds"},
            {"Email": "pasted@example.com", "City": "Leeds"})
        self.assertEqual(kept["Email"], "pasted@example.com")
        self.assertEqual(conflicts, ["Email"])

    def test_plan_step_corrects_page_prefill_at_first_encounter(self):
        # kit-native regression: the page pre-filled a wrong Email and
        # Current employer; stale portal data must not beat the planned
        # answer (zoo held 4/6 before this fix).
        fields = [{"type": "email", "label": "Email", "required": True,
                   "value": "wrong@example.com", "options": []},
                  {"type": "text", "label": "Current employer",
                   "required": False, "value": "Old Employer", "options": []}]
        items, missing = forms.plan_step(
            fields, {"Email": "alex@example.com",
                     "Current employer": "Northwind Ltd"}, {}, "", set())
        self.assertEqual(missing, [])
        self.assertEqual([i["status"] for i in items], ["answer", "answer"])
        self.assertEqual([i["value"] for i in items],
                         ["alex@example.com", "Northwind Ltd"])

    def test_plan_step_keeps_later_appearing_words_flagged(self):
        # A differing value appearing only after Visaly first planned the
        # box (candidate paste / browser autofill / CV parse) still wins.
        fields = [{"type": "email", "label": "Email", "required": True,
                   "value": "", "options": []}]
        encountered = set()
        forms.plan_step(fields, {"Email": "planned@example.com"}, {}, "",
                        encountered)
        fields[0]["value"] = "pasted@example.com"
        items, missing = forms.plan_step(
            fields, {"Email": "planned@example.com"}, {}, "", encountered)
        self.assertEqual(missing, [])
        self.assertEqual(items[0]["status"], "prefilled")
        self.assertEqual(items[0]["value"], "pasted@example.com")
        self.assertEqual(items[0]["provenance"], "browser-autofill")
        self.assertTrue(items[0]["autofill_conflict"])

    def test_plan_step_keeps_written_draft_at_first_encounter(self):
        fields = [{"type": "textarea", "label": "Why us?", "required": True,
                   "value": "My saved draft.", "options": []}]
        items, _missing = forms.plan_step(
            fields, {"Why us?": "Planned essay."}, {}, "", set())
        self.assertEqual(items[0]["status"], "prefilled")
        self.assertEqual(items[0]["value"], "My saved draft.")

    def test_trust_check_flags_browser_autofill(self):
        got = trustcheck.build(
            answers={"Email": "pasted@example.com"},
            sources={"Email": "browser-autofill"})
        item = got["items"][0]
        self.assertEqual(item["provenance"], "browser-autofill")
        self.assertIn("check-this", item["flags"])
        self.assertTrue(any("Already in the box" in w
                            for w in got["warnings"]))

    def test_credential_overlays_never_touched(self):
        self.assertEqual(downloads.overlay_action(
            "1Password — saved login"), "never-touch")
        self.assertEqual(downloads.overlay_action(
            "anything", has_password=True), "never-touch")
        self.assertEqual(downloads.overlay_action(
            "Autofill suggested address"), "scroll-clear")
        self.assertEqual(downloads.overlay_action(
            "Newsletter signup"), "dismiss-allowed")

    def test_helper_paste_and_overlay_guards_present(self):
        fill = (ROOT / "src/ja/web/fill.js").read_text("utf-8")
        self.assertIn("onCandidatePaste", fill)
        self.assertIn("addEventListener('paste'", fill)
        self.assertIn("password-manager and browser-autofill", fill)
        self.assertIn("autofillUnknown", fill)
        # page pre-fill corrected; candidate-touched words kept (kit-native)
        self.assertIn("candidateOwn", fill)
        self.assertIn("touched.has(el)", fill)
        self.assertNotIn("navigator.clipboard.writeText", fill)


@unittest.skipUnless(os.environ.get("JA_TEST_RENDER"),
                     "Set JA_TEST_RENDER for browser tests")
class BrowserCopyTests(unittest.TestCase):
    def test_download_and_print_captured(self):
        from playwright.sync_api import sync_playwright
        with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
            browser = pw.chromium.launch(chromium_sandbox=False)
            context = browser.new_context(accept_downloads=True)
            page = context.new_page()
            page.set_content(
                "<h1>Application received</h1>"
                "<a download='confirmation.pdf' href='data:application/pdf;"
                "base64,JVBERi0xLjQgZmljdGlvbmFsCiUlRU9GCg=='>"
                "Download confirmation</a>")
            trace = {}
            forms.capture_copies(
                page, {"candidate_folder": tmp, "company": "Northwind",
                       "title": "Designer"}, trace)
            self.assertEqual(len(trace["downloads"]), 1, trace)
            kept = Path(trace["downloads"][0]["file"])
            self.assertTrue(kept.read_bytes().startswith(b"%PDF-"))
            # print copy where no download control works
            page.set_content("<h1>Review your application</h1><p>Words</p>")
            trace2 = {}
            forms.capture_copies(
                page, {"candidate_folder": tmp, "company": "Northwind",
                       "title": "Designer"}, trace2, review=True)
            self.assertEqual(len(trace2["downloads"]), 1, trace2)
            self.assertTrue(Path(trace2["downloads"][0]["file"])
                            .read_bytes().startswith(b"%PDF-"))
            browser.close()


if __name__ == "__main__":
    unittest.main()
