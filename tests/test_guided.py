"""Guided mode + wrong-account detection (Muse Visaly Bit 13)."""

import os
import unittest

from ja import forms, guided, ledger, structure

PARKED = [
    {"label": "Skill level", "reason_code": "uninspectable", "required": True,
     "type": "x-skill-picker", "role": "", "kit_hint": "x-skill-picker::",
     "rect": {"x": 40, "y": 500, "width": 320, "height": 44}},
    {"label": "Extra questions", "reason_code": "uninspectable",
     "required": False, "type": "iframe", "role": "",
     "rect": {"x": 40, "y": 700, "width": 420, "height": 260}},
    {"label": "Card payment", "reason_code": "uninspectable", "required": True,
     "type": "iframe", "kit_hint": "iframe::stripe"},
    {"label": "Signature", "reason_code": "signature", "required": True},
    {"label": "Why us?", "reason_code": "no_answer", "required": True},
]

EXPECTED = {"name": "Alex Rivera", "email": "alex@example.com"}


class GuidedQueueTests(unittest.TestCase):
    def test_queue_is_unreadable_only_required_first(self):
        queue = guided.queue(PARKED, {"width": 1200, "height": 800})
        self.assertEqual(["Skill level", "Extra questions"],
                         [item["label"] for item in queue])
        self.assertIn("Box 1 of 2", queue[0]["instruction"])
        self.assertIn('"Skill level"', queue[0]["instruction"])
        self.assertIn("halfway down", queue[0]["instruction"])

    def test_payment_and_signature_never_guided(self):
        for item in PARKED:
            if item["label"] in ("Card payment", "Signature", "Why us?"):
                self.assertFalse(guided.assistable(item), item["label"])
        self.assertTrue(guided.sensitive({"label": "Bank account details"}))
        self.assertTrue(guided.sensitive({"src": "https://js.stripe.com/v3"}))

    def test_fingerprint_is_shape_only(self):
        one = guided.fingerprint(PARKED[0])
        renamed = guided.fingerprint({**PARKED[0], "label": "Something else"})
        self.assertEqual(one, renamed)
        self.assertNotIn("Skill", one)

    def test_verify_filled_mismatch_and_unchanged(self):
        before = {"parked": [
            {"label": "Skill level", "reason_code": "uninspectable"},
            {"label": "Extra questions", "reason_code": "uninspectable"}]}
        filled = {"parked": [
            {"label": "Extra questions", "reason_code": "uninspectable"}]}
        got = guided.verify(before, filled, "Skill level")
        self.assertTrue(got["ok"])
        self.assertEqual("filled-by-candidate-assisted", got["outcome"])
        # candidate filled the wrong box: target still parks, other changed
        wrong = {"parked": [
            {"label": "Skill level", "reason_code": "uninspectable"}]}
        got = guided.verify(before, wrong, "Skill level")
        self.assertFalse(got["ok"])
        self.assertEqual("mismatch", got["outcome"])
        got = guided.verify(before, before, "Skill level")
        self.assertFalse(got["ok"])
        self.assertEqual("unchanged", got["outcome"])
        got = guided.verify(before, {"parked": []}, "Skill level",
                            step_advanced=True)
        self.assertTrue(got["ok"])

    def test_ledger_assisted_outcome_and_parked_enrichment(self):
        inventories = {"dom": [
            {"id": "a", "label": "Skill level", "type": "x-skill-picker",
             "required": True, "uninspectable": "cannot look inside",
             "expected": ["dom"],
             "rect": {"x": 1, "y": 2, "width": 320, "height": 44},
             "kit_hint": "x-skill-picker::"}],
            "a11y": [], "tab": []}
        got = ledger.reconcile(inventories)
        self.assertFalse(got["filled_ok"])
        self.assertTrue(got["parked"][0]["assistable"])
        self.assertEqual("x-skill-picker::", got["parked"][0]["kit_hint"])
        done = ledger.reconcile(inventories, {"Skill level": "assisted"})
        self.assertTrue(done["filled_ok"])
        self.assertEqual(1, done["summary"]["assisted"])
        self.assertEqual([], done["parked"])


class WrongAccountTests(unittest.TestCase):
    def test_no_signal_no_claim(self):
        self.assertEqual("unknown", guided.assess_account(EXPECTED, [])["state"])
        self.assertEqual("unknown",
                         guided.assess_account({}, ["signed in as Jane Doe"])["state"])
        self.assertEqual("unknown", guided.assess_account(
            EXPECTED, ["Careers home", "Apply now"])["state"])

    def test_match_by_email_and_name(self):
        self.assertEqual("match", guided.assess_account(
            EXPECTED, ["Account: alex@example.com"])["state"])
        self.assertEqual("match", guided.assess_account(
            EXPECTED, ["signed in as Alex Rivera"])["state"])

    def test_strong_mismatch_blocks_asking(self):
        got = guided.assess_account(EXPECTED, ["signed in as jane.doe@other.example"])
        self.assertEqual("mismatch", got["state"])
        self.assertTrue(got["block"])
        self.assertNotIn("jane", got["words"])  # observed identity never echoed
        got = guided.assess_account(EXPECTED, ["signed in as Jane Doe"])
        self.assertEqual("mismatch", got["state"])
        self.assertTrue(got["block"])

    def test_weak_signals_never_block(self):
        for hints in (["signed in as AR"], ["signed in as Alex"],
                      ["Account alex.rivera@work.example"]):
            got = guided.assess_account(EXPECTED, hints)
            self.assertEqual("weak", got["state"], hints)
            self.assertFalse(got["block"], hints)

    def test_sso_chooser_and_confirmed_host_excluded(self):
        got = guided.assess_account(EXPECTED, ["signed in as Jane Doe"],
                                    host="accounts.google.com")
        self.assertEqual("unknown", got["state"])
        got = guided.assess_account(EXPECTED, ["signed in as Jane Doe"],
                                    host="jobs.example.com",
                                    confirmed_hosts=("jobs.example.com",))
        self.assertEqual("confirmed", got["state"])
        self.assertFalse(got["block"])

    def test_account_confirmed_trait_never_shared(self):
        self.assertIn("account_confirmed", structure.TRAITS)
        self.assertNotIn("account_confirmed", structure.SHAREABLE_TRAITS)
        entry = {"kind": "host_trait", "fingerprint": "account_confirmed",
                 "host": "jobs.example.com", "ok": 5}
        self.assertIsNone(structure._clean_entry(entry))


PAGE = """<header><span>Signed in as Jane Doe</span>
<a aria-label="Account jane.doe@other.example">Account</a></header>
<form><label>Full name <input name=name required value="Alex Rivera"></label>
<div><p>Skill level</p><x-skill-picker aria-label="Skill level"
aria-required="true" tabindex="0" style="display:block;width:320px;height:44px">
</x-skill-picker></div>
<iframe title="Payment" sandbox="allow-scripts"
srcdoc="<label>Card number <input></label>"
style="width:420px;height:260px"></iframe>
<button>Submit application</button></form>
<script>
const picker = document.querySelector('x-skill-picker');
const root = picker.attachShadow({mode: 'closed'});
root.innerHTML = '<input aria-label="Skill level">';
</script>"""


@unittest.skipUnless(os.environ.get("JA_TEST_RENDER"),
                     "Set JA_TEST_RENDER for browser tests")
class GuidedInABrowserTests(unittest.TestCase):
    def test_closed_component_guided_payment_frame_not_and_hints(self):
        from playwright.sync_api import sync_playwright

        with sync_playwright() as driver:
            browser = driver.chromium.launch(args=["--no-sandbox"])
            page = browser.new_page()
            page.route("**/*", lambda route: route.fulfill(
                status=200, content_type="text/html", body=PAGE))
            page.goto("https://jobs.example.com/apply")
            got = page.evaluate(forms.LEDGER_JS, {})
            reconciled = ledger.reconcile(got["inventories"])
            parked = {p["label"]: p for p in reconciled["parked"]}
            self.assertIn("Skill level", parked)
            self.assertTrue(parked["Skill level"]["assistable"])
            payment = [p for p in reconciled["parked"]
                       if "payment" in p["label"].lower()]
            self.assertTrue(payment, reconciled["parked"])
            self.assertFalse(payment[0]["assistable"])
            queue = guided.queue(reconciled["parked"])
            self.assertEqual(["Skill level"], [q["label"] for q in queue])
            hints = page.evaluate(forms.ACCOUNT_HINTS_JS)
            assessed = guided.assess_account(EXPECTED, hints,
                                             host="jobs.example.com")
            self.assertEqual("mismatch", assessed["state"])
            self.assertTrue(assessed["block"])
            browser.close()


if __name__ == "__main__":
    unittest.main()
