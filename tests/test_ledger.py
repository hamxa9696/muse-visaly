"""Completeness accounting (Bit 2): three inventories, one ledger, no silent skips."""

import os
import tempfile
import unittest
from pathlib import Path

from ja import fillsession, forms, ledger


def entry(label, **kw):
    return {"id": kw.pop("id", label), "label": label, **kw}


class ReconcileTests(unittest.TestCase):
    def test_a_control_only_one_inventory_sees_is_parked_not_missed(self):
        got = ledger.reconcile({
            "dom": [entry("Email", type="email", required=True, value_present=True)],
            "a11y": [entry("Email", role="textbox", required=True)],
            "tab": [entry("Email"), entry("Mystery box", parked_reason=ledger.REASONS["unread"])],
        })
        parked = {p["label"]: p for p in got["parked"]}
        self.assertIn("Mystery box", parked)
        self.assertTrue(got["complete"])
        self.assertFalse(got["submit_ok"])

    def test_a_disagreement_is_parked_with_a_plain_reason(self):
        got = ledger.reconcile({
            "dom": [entry("Start date", type="text", required=True)],
            "a11y": [],
            "tab": [entry("Start date")],
        })
        self.assertEqual(1, got["summary"]["disagreements"])
        self.assertIn("one way but not another", got["parked"][0]["reason"])

    def test_a_required_unaccounted_field_blocks_the_filled_verdict(self):
        got = ledger.reconcile({
            "dom": [entry("Email", type="email", required=True, value_present=True),
                    entry("Visa status", type="text", required=True)],
            "a11y": [entry("Email", role="textbox", required=True),
                     entry("Visa status", role="textbox", required=True)],
            "tab": [entry("Email"), entry("Visa status")],
        })
        self.assertFalse(got["filled_ok"])
        self.assertEqual(["Visa status"], got["summary"]["required_unaccounted"])
        # an optional known question with no answer does not block, and is not
        # presented as work for the candidate
        got = ledger.reconcile({
            "dom": [entry("Nickname", type="text")],
            "a11y": [entry("Nickname", role="textbox")],
            "tab": [entry("Nickname")],
        })
        self.assertTrue(got["filled_ok"])
        self.assertEqual([], got["parked"])
        self.assertEqual(1, got["counts"]["parked"])  # still dispositioned

    def test_a_honeypot_is_dispositioned_and_never_filled(self):
        got = ledger.reconcile({
            "dom": [entry("Leave this empty", type="text", honeypot=True,
                          expected=["dom"])],
            "a11y": [], "tab": [],
        })
        self.assertEqual(1, got["counts"]["honeypot"])
        self.assertEqual([], got["parked"])
        self.assertTrue(got["filled_ok"])

    def test_groups_and_composites_count_once(self):
        members = [entry("Visa?", id=f"r{i}", group="radio:visa", type="radio",
                         required=True, value_present=i == 1) for i in range(3)]
        date = [entry("Start date", id=f"d{i}", group="date:start", type="select",
                      required=True, value_present=True) for i in range(3)]
        got = ledger.reconcile({"dom": members + date, "a11y": members + date,
                                "tab": [members[0], date[0]]})
        self.assertEqual(2, got["summary"]["questions"])
        self.assertEqual(2, got["counts"]["filled"])
        self.assertTrue(got["filled_ok"])

    def test_uninspectable_and_signature_park_and_block_submit(self):
        got = ledger.reconcile({
            "dom": [entry("a frame from another site", uninspectable="cannot look inside",
                          expected=["dom"]),
                    entry("Signature", signature=True, expected=["dom"])],
            "a11y": [], "tab": [],
        })
        self.assertEqual(1, got["counts"]["uninspectable"])
        self.assertEqual(2, len(got["parked"]))
        self.assertFalse(got["submit_ok"])

    def test_duplicate_labels_stay_separate_questions(self):
        first = entry("Reference email", id="a", type="email", required=True,
                      value_present=True)
        second = entry("Reference email", id="b", type="email", required=True)
        got = ledger.reconcile({"dom": [first, second], "a11y": [first, second],
                                "tab": [first, second]})
        self.assertEqual(2, got["summary"]["questions"])
        self.assertFalse(got["filled_ok"])  # the empty twin is not hidden by the filled one

    def test_buttons_and_navigation_are_not_questions(self):
        got = ledger.reconcile({
            "dom": [entry("Submit", type="submit", question=False),
                    entry("Home", type="a", question=False)],
            "a11y": [entry("Submit", role="button", question=False),
                     entry("Home", role="link", question=False)],
            "tab": [entry("Submit"), entry("Home")],
        })
        self.assertEqual(2, got["counts"]["not-a-question"])
        self.assertTrue(got["submit_ok"])


class SessionLedgerTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.folder = Path(self.root.name)
        # a candidate database, as the app makes it
        from ja import db
        with db.transaction(self.folder, create=True):
            pass
        fillsession.start(self.folder, "APP-1", "https://jobs.example.com/apply",
                          answers={"Email": "a@example.com"})

    def test_the_ledger_summary_is_persisted_with_the_session(self):
        inventories = {
            "dom": [entry("Email", type="email", required=True, value_present=True)],
            "a11y": [entry("Email", role="textbox", required=True)],
            "tab": [entry("Email")],
        }
        fillsession.record_result(self.folder, "APP-1", {
            "ok": True, "filled_labels": ["Email"], "left": [], "reasons": {},
            "inventories": inventories})
        session = fillsession.get(self.folder, "APP-1")
        self.assertEqual("done", session["state"])
        self.assertEqual(1, session["ledger"]["counts"]["filled"])
        self.assertTrue(session["ledger"]["filled_ok"])

    def test_a_required_unaccounted_field_is_never_recorded_done(self):
        inventories = {
            "dom": [entry("Email", type="email", required=True, value_present=True),
                    entry("Visa status", type="text", required=True)],
            "a11y": [entry("Email", role="textbox", required=True),
                     entry("Visa status", role="textbox", required=True)],
            "tab": [entry("Email"), entry("Visa status")],
        }
        fillsession.record_result(self.folder, "APP-1", {
            "ok": True, "filled_labels": ["Email"], "left": [], "reasons": {},
            "inventories": inventories})
        session = fillsession.get(self.folder, "APP-1")
        self.assertEqual("parked", session["state"])
        self.assertIn("Visa status", session["reason"])
        self.assertIn("Visa status", [p["label"] for p in session["parked"]])

    def test_multi_step_results_merge_filled_and_clear_parked(self):
        # Step 1 fills Email, parks Years (hidden step not yet readable);
        # step 2 fills Years. Neither attempt may erase the other.
        fillsession.record_result(self.folder, "APP-1", {
            "ok": True, "filled_labels": ["Email"], "left": ["Years"],
            "reasons": {"Years": "not readable yet"}})
        fillsession.record_result(self.folder, "APP-1", {
            "ok": True, "filled_labels": ["Years"], "left": [],
            "reasons": {}})
        session = fillsession.get(self.folder, "APP-1")
        self.assertEqual(["Email", "Years"], session["filled"])
        self.assertEqual([], session["parked"])


PAGE = """<!doctype html><title>Apply</title><form>
  <label>Email <input type=email name=email required value="a@example.com"></label>
  <fieldset><legend>Do you need a visa?</legend>
    <label><input type=radio name=visa value=yes> Yes</label>
    <label><input type=radio name=visa value=no checked> No</label></fieldset>
  <label style="position:absolute;left:-9999px">Leave this empty
    <input type=text name=hp tabindex="-1" autocomplete="off"></label>
  <div tabindex="0" aria-label="Drawn question?">Drawn question?</div>
  <x-signature-pad aria-label="Signature"></x-signature-pad>
  <closed-input aria-label="Secret question"></closed-input>
  <iframe title="Application form" src="https://other.example.net/form"
          width="400" height="300"></iframe>
  <label>Cover note <div contenteditable="true" role="textbox"
        aria-label="Cover note"></div></label>
  <div id=later></div>
  <button>Submit application</button></form>
  <script>
    class Closed extends HTMLElement {
      constructor() { super(); this.attachShadow({mode: 'closed'})
        .innerHTML = '<input aria-label="inner">'; } }
    customElements.define('closed-input', Closed);
    class Pad extends HTMLElement {
      constructor() { super(); this.attachShadow({mode: 'closed'})
        .innerHTML = '<canvas></canvas>'; } }
    customElements.define('x-signature-pad', Pad);
  </script>"""


@unittest.skipUnless(os.environ.get("JA_TEST_RENDER"), "Set JA_TEST_RENDER for browser tests")
class LedgerInABrowserTests(unittest.TestCase):
    """The real collector in real Chromium: every control accounted for."""

    def ledger_of(self, page, outcomes=None):
        got = page.evaluate(forms.LEDGER_JS, outcomes or {})
        return got, ledger.reconcile(got["inventories"])

    def test_every_control_is_dispositioned(self):
        from playwright.sync_api import sync_playwright

        with sync_playwright() as driver:
            browser = driver.chromium.launch(args=["--no-sandbox"])
            page = browser.new_page()
            page.route("**/*", lambda route: route.fulfill(
                status=200, content_type="text/html", body=PAGE))
            page.goto("https://jobs.example.com/apply")
            got, reconciled = self.ledger_of(page)
            labels = {e["label"]: e for e in reconciled["entries"]}
            parked = {p["label"]: p for p in reconciled["parked"]}
            # filled question and one radio group, counted once
            self.assertEqual("filled", labels["Email"]["disposition"])
            self.assertEqual("filled", labels["Do you need a visa?"]["disposition"])
            # honeypot dispositioned, not a candidate question
            self.assertEqual(1, reconciled["counts"]["honeypot"])
            self.assertNotIn("Leave this empty", parked)
            # div-soup tab stop parked as unread, never skipped
            self.assertIn("Drawn question?", parked)
            # closed component and cross-origin frame recorded uninspectable
            self.assertIn("Secret question", parked)
            self.assertEqual("uninspectable",
                             labels["Secret question"]["disposition"])
            self.assertTrue(any("another site" in p["reason"]
                                for p in reconciled["parked"]))
            # signature pad parked for the candidate
            self.assertTrue(any("signature" in p["reason"]
                                for p in reconciled["parked"]))
            # rich text accounted as a question; submit is not one
            self.assertIn("Cover note", labels)
            self.assertEqual("not-a-question", labels["Submit application"]["disposition"])
            self.assertTrue(reconciled["complete"])
            self.assertFalse(reconciled["submit_ok"])
            # conditional reveal: a field that appears later is re-inventoried
            page.evaluate("""() => { document.getElementById('later').innerHTML =
              '<label>Notice period <input name=notice required></label>'; }""")
            _got, again = self.ledger_of(page)
            self.assertIn("Notice period",
                          {p["label"] for p in again["parked"]})
            self.assertFalse(again["filled_ok"])
            browser.close()
