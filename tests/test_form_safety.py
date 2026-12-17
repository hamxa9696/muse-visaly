"""Form-safety regression tests: never-touch secrets, submit-like Next,
ledger accounting, and the H/M clusters around them. Each test names the
defect it guards so a future loosening fails loudly."""

import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from ja import (adjacent, blocks, docforms, downloads, formlearn, forms,
                heal, ledger, screening, steps, structure, trustcheck,
                understand, values, vision, workerroute)
from ja.db import transaction

ROOT = Path(__file__).resolve().parents[1]


def field(label, kind="text", required=True, options=None, **more):
    return {"label": label, "type": kind, "required": required,
            "options": options or [], **more}


def entry(label, **kw):
    base = {"label": label, "type": "text", "role": "", "required": True,
            "question": True}
    base.update(kw)
    return base


class NeverTouchTests(unittest.TestCase):
    """C1: OTP/verification/password never filled with the email, never AI."""

    def test_never_touch_labels_and_attributes(self):
        for label in ("Email verification code", "One-time code", "OTP",
                      "Password", "Enter the code we emailed you",
                      "Security code", "2FA code", "Confirm your password"):
            self.assertTrue(screening.never_touch(label), label)
        self.assertTrue(screening.never_touch(
            "Code", {"type": "text", "auto": "one-time-code"}))
        self.assertTrue(screening.never_touch("Anything", {"type": "password"}))
        self.assertFalse(screening.never_touch("Email address"))
        self.assertFalse(screening.never_touch("Confirm email"))

    def test_classify_and_bank_refuse_never_touch(self):
        self.assertIsNone(understand.classify("Email verification code")[0])
        self.assertIsNone(screening.rule_category("email verification code"))
        bank = {"Email": {"value": "alex@example.com"}}
        self.assertIsNone(understand.bank_match(
            bank, "Email verification code")[0])
        self.assertFalse(screening.bankable("Verification code")[0])
        self.assertTrue(screening.misplaced(
            "Verification code", "alex@example.com", {}))

    def test_resolve_parks_and_never_asks_ai(self):
        with tempfile.TemporaryDirectory() as tmp:
            facts = screening.Facts(Path(tmp), {}, {}, "")
            called = []
            answers, report = screening.resolve(
                [field("Email verification code"), field("Password", "password")],
                facts, host="test",
                invoker=lambda *a, **k: called.append(a) or {})
            self.assertEqual({}, answers)
            self.assertEqual([], called)
            parked = {p["label"] for p in report["parked"]}
            self.assertEqual({"Email verification code", "Password"}, parked)

    def test_plan_step_never_fills_never_touch_or_assessment(self):
        fields = [field("Email verification code"), field("Assessment"),
                  field("Email")]
        answers = {"Email verification code": "alex@example.com",
                   "Assessment": "Yes", "Email": "alex@example.com"}
        items, _missing = forms.plan_step(fields, answers, {}, "")
        by_label = {i["label"]: i for i in items}
        self.assertEqual("unanswered", by_label["Email verification code"]["status"])
        self.assertEqual("unanswered", by_label["Assessment"]["status"])
        self.assertEqual("answer", by_label["Email"]["status"])

    def test_docforms_parks_never_touch(self):
        self.assertTrue(docforms.park_reason(field("OTP_code")))
        self.assertTrue(docforms.park_reason(field("EmailVerificationCode")))


class NavKindTests(unittest.TestCase):
    """C2: Continue/Proceed/Apply/Send/Confirm are submit unless clear
    multi-step progress proves otherwise."""

    def test_submit_like_without_progress(self):
        for label in ("Continue", "Proceed", "Apply", "Send", "Confirm",
                      "Continue application", "Submit application"):
            self.assertEqual("submit", steps.nav_kind(label), label)

    def test_clear_multistep_progress_allows_next(self):
        progress = {"current": 1, "total": 3}
        self.assertEqual("next", steps.nav_kind("Continue", progress))
        self.assertEqual("next", steps.nav_kind("Next", progress))
        self.assertEqual("next", steps.nav_kind("Save and continue"))

    def test_final_or_review_step_is_submit(self):
        self.assertEqual("submit", steps.nav_kind(
            "Next", {"current": 3, "total": 3}))
        self.assertEqual("submit", steps.nav_kind(
            "Save and continue", {"current": 1, "total": 3}, review=True))
        self.assertEqual("submit", steps.nav_kind("Continue", review=True))

    def test_guided_pick_cannot_reclassify_submit_as_next(self):
        page = mock.Mock()
        page.title.return_value = "Apply"
        page.url = "https://jobs.example.com/apply"
        page.evaluate.return_value = ["Continue", "Back"]
        trace = {"asked": [], "guided": {}}
        advisor = lambda *a: {"label": "Continue", "kind": "next"}
        with mock.patch.object(forms, "advisor", advisor), \
                mock.patch.object(forms, "button",
                                  return_value=("Continue", object())):
            pick = forms.guided(page, "advance", trace,
                                progress=None, review=False)
        self.assertEqual("submit", pick[2])


class LedgerFailureTests(unittest.TestCase):
    """C3: ledger failure blocks advance/submit."""

    def test_step_ledger_failure_raises(self):
        page = mock.Mock()
        page.evaluate.side_effect = RuntimeError("boom")
        with self.assertRaisesRegex(ValueError, "FORM_INCOMPLETE"):
            forms.step_ledger(page, [], [])

    def test_fill_js_ledger_failure_blocks_ready(self):
        for rel in ("extension/fill.js", "src/ja/web/fill.js"):
            text = (ROOT / rel).read_text("utf-8")
            self.assertIn("filled_ok: false, submit_ok: false, failed: true",
                          text, rel)


class BankNegationTests(unittest.TestCase):
    """H1: negated bank questions never answer the plain form, or reverse."""

    def test_bank_match_negation_mismatch(self):
        bank = {"Do you require sponsorship?": {"value": "Yes"}}
        self.assertIsNone(understand.bank_match(
            bank, "Do you not require sponsorship?")[0])
        bank = {"Are you not authorised to work?": {"value": "No"}}
        self.assertIsNone(understand.bank_match(
            bank, "Are you authorised to work?")[0])

    def test_same_meaning_negation_mismatch(self):
        bank = {"require sponsorship": {"value": "Yes"}}
        got = screening.same_meaning_entry(bank, "not require sponsorship")
        self.assertIsNone(got[0])

    def test_alias_negation_mismatch(self):
        bank = {"Do you require sponsorship with visa help?":
                {"value": "Yes please", "source": "candidate"},
                "Do you not require sponsorship with visa help?":
                {"value": "Yes please", "source": "candidate"}}
        for rule in formlearn._aliases(bank):
            self.assertFalse(
                {"Do you require sponsorship with visa help?",
                 "Do you not require sponsorship with visa help?"}
                <= set(rule.get("labels") or []))


class BareAssessmentTests(unittest.TestCase):
    """H2: bare Assessment/test/coding/work sample/case study parked."""

    LABELS = ("Assessment", "Test", "Coding", "Work sample", "Case study")

    def test_adjacent_parks_bare_labels(self):
        for label in self.LABELS:
            self.assertTrue(adjacent.park_reason(field(label)), label)
            self.assertEqual("assessment", adjacent.classify(label), label)

    def test_docforms_and_vision_and_formlearn_park(self):
        for label in self.LABELS:
            self.assertTrue(docforms.park_reason(field(label)), label)
            self.assertTrue(vision.never(label), label)
            self.assertTrue(formlearn.sensitive(label), label)
            self.assertIsNone(understand.classify(label)[0], label)


class LedgerPrecedenceTests(unittest.TestCase):
    """H3/H4/H5: value_present never overrides parked/uninspectable/
    declaration; duplicate labels need count/index; serious codes block."""

    def test_declaration_value_present_parks(self):
        inv = {"dom": [entry("I agree to the terms", type="checkbox",
                             value_present=True)]}
        result = ledger.reconcile(inv, {})
        self.assertFalse(result["submit_ok"])
        self.assertEqual("declaration", result["parked"][0]["reason_code"])

    def test_declaration_explicit_filled_accounts(self):
        inv = {"dom": [entry("I agree to the privacy notice",
                             type="checkbox", value_present=True)]}
        result = ledger.reconcile(inv, {"I agree to the privacy notice": "filled"})
        self.assertTrue(result["submit_ok"])

    def test_uninspectable_overrides_value_present(self):
        inv = {"dom": [entry("Email", type="email", value_present=True,
                             uninspectable="cannot look inside")]}
        result = ledger.reconcile(inv, {"Email": "filled"})
        self.assertFalse(result["submit_ok"])
        self.assertEqual("uninspectable", result["parked"][0]["reason_code"])

    def test_parked_reason_overrides_filled(self):
        inv = {"dom": [entry("Email", type="email", value_present=True,
                             parked_reason="Visaly could not read this box")]}
        result = ledger.reconcile(inv, {"Email": "filled"})
        self.assertFalse(result["submit_ok"])
        self.assertEqual("unread", result["parked"][0]["reason_code"])

    def test_assisted_and_verified_override(self):
        inv = {"dom": [entry("Drawn question", uninspectable="cannot look")]}
        for outcome in ("assisted", "verified"):
            result = ledger.reconcile(inv, {"Drawn question": outcome})
            self.assertTrue(result["submit_ok"], outcome)

    def test_duplicate_bare_outcome_accounts_none(self):
        inv = {"dom": [entry("Email", type="radio"),
                       entry("Email", type="radio")]}
        result = ledger.reconcile(inv, {"Email": "filled"})
        self.assertFalse(result["filled_ok"])

    def test_duplicate_indexed_and_counted_outcomes(self):
        inv = {"dom": [entry("Email", type="radio"),
                       entry("Email", type="radio")]}
        result = ledger.reconcile(inv, {"Email#1": "filled", "Email#2": "filled"})
        self.assertTrue(result["filled_ok"])
        result = ledger.reconcile(inv, {"Email": ["filled", "filled"]})
        self.assertTrue(result["filled_ok"])
        result = ledger.reconcile(inv, {"Email": ["filled"]})
        self.assertFalse(result["filled_ok"])

    def test_serious_reason_codes_block_submit(self):
        cases = [
            ("this measures your own ability: take the test yourself",
             "assessment"),
            ("Visaly never types passwords or verification codes",
             "never_touch"),
            ("bank or payment details: type these yourself", "payment"),
            ("a captcha robot check", "captcha"),
            ("another person's details", "other_person"),
        ]
        for reason, code in cases:
            inv = {"dom": [entry("Question", required=False,
                                 parked_reason=reason)]}
            result = ledger.reconcile(inv, {})
            self.assertFalse(result["submit_ok"], reason)
            self.assertEqual(code, result["parked"][0]["reason_code"], reason)

    def test_js_ledger_parity_markers(self):
        for rel in ("extension/fill.js",):
            text = (ROOT / rel).read_text("utf-8")
            for marker in ("reasonCode", "filledCounts", "labelTotals",
                           "'never_touch'", "'declaration'", "'assessment'"):
                self.assertIn(marker, text, (rel, marker))
        self.assertIn("reasonCode", forms.LEDGER_JS)
        self.assertIn("filledCounts", forms.LEDGER_JS)


class TrustcheckTests(unittest.TestCase):
    """H6: submit_ok false and declarations block ready."""

    def test_submit_ok_false_blocks_ready(self):
        check = trustcheck.build(
            answers={"Email": "alex@example.com"},
            ledger={"filled_ok": True, "submit_ok": False,
                    "parked": [{"label": "I agree", "reason_code": "declaration",
                                "required": False}]})
        self.assertFalse(check["ready"])
        self.assertTrue(check["blockers"])

    def test_serious_optional_parked_blocks_ready(self):
        check = trustcheck.build(
            answers={"Email": "alex@example.com"},
            parked=[{"label": "Assessment", "reason_code": "assessment",
                     "required": False}])
        self.assertFalse(check["ready"])

    def test_declaration_answer_not_candidate_blocks(self):
        check = trustcheck.build(
            answers=[{"label": "I agree to the terms", "value": "Yes",
                      "source": "model"}])
        self.assertFalse(check["ready"])
        self.assertTrue(any("declaration" in b.lower()
                            for b in check["blockers"]))


class VisionTests(unittest.TestCase):
    """H7: learned identity, slider value, never labels, Yes != I agree."""

    def proposal(self, label="Do you agree?", options=("Yes", "No")):
        return vision.validate_proposal({
            "kind": "choice", "label": label, "confidence": 0.9,
            "point": {"x": 0.5, "y": 0.5},
            "options": [{"text": text, "point": {"x": 0.2 + 0.3 * i, "y": 0.5}}
                        for i, text in enumerate(options)]})

    def test_yes_is_not_i_agree(self):
        good = self.proposal(options=("I agree", "I disagree"))
        self.assertIsNone(vision.plan_execution(good, "Yes"))
        good = self.proposal()
        self.assertIsNone(vision.plan_execution(good, "I agree"))

    def test_never_labels(self):
        for label in ("I declare this is true", "Consent", "Assessment",
                      "Card number", "Bank account", "Date of birth"):
            self.assertTrue(vision.never(label), label)

    def test_learned_entry_refuses_never_label(self):
        good = self.proposal(label="Date of birth")
        plan = vision.plan_execution(good, "Yes")
        entry_row = {"label": "Date of birth",
                     "rect": {"x": 0, "y": 0, "width": 100, "height": 40}}
        self.assertIsNone(vision.learned_entry(entry_row, good, plan, None))

    def test_learned_identity_label_mismatch_refused(self):
        good = self.proposal(label="Willing to relocate?")
        plan = vision.plan_execution(good, "Yes")
        entry_row = {"label": "Willing to relocate?",
                     "rect": {"x": 0, "y": 0, "width": 100, "height": 40},
                     "kit_hint": "canvas::x"}
        crop = {"x": 0, "y": 0, "width": 100, "height": 40}
        record = vision.learned_entry(entry_row, good, plan, crop)
        other = {"label": "Authorised to work?",
                 "rect": {"x": 0, "y": 0, "width": 100, "height": 40},
                 "kit_hint": "canvas::x"}
        self.assertIsNone(vision.learned_execution(record, other, "Yes"))

    def test_slider_learned_value_must_match_exactly(self):
        slider = vision.validate_proposal({
            "kind": "slider", "label": "Years of experience",
            "confidence": 0.9, "point": {"x": 0.5, "y": 0.5},
            "options": [{"text": "0", "point": {"x": 0.1, "y": 0.5}},
                        {"text": "10", "point": {"x": 0.9, "y": 0.5}}]})
        plan = vision.plan_execution(slider, "4")
        self.assertEqual(4, plan["value"])
        entry_row = {"label": "Years of experience",
                     "rect": {"x": 0, "y": 0, "width": 200, "height": 40},
                     "kit_hint": "canvas::slider"}
        crop = {"x": 0, "y": 0, "width": 200, "height": 40}
        record = vision.learned_entry(entry_row, slider, plan, crop)
        self.assertEqual(4, record["slider_value"])
        self.assertIsNotNone(vision.learned_execution(record, entry_row, "4"))
        self.assertIsNone(vision.learned_execution(record, entry_row, "7"))


class FormlearnNodeTests(unittest.TestCase):
    """H8: operate node labels secrets/consent/confirm/agree."""

    def nodes(self, texts):
        raw = [{"tag": "div", "parent": -1},
               {"tag": "input", "type": "text", "parent": 0, "target": True}]
        for text in texts:
            raw.append({"tag": "button", "text": text, "parent": 0})
        return formlearn.clean_nodes(raw)

    def test_click_confirm_agree_consent_refused(self):
        for text in ("Confirm", "Agree", "I agree", "Consent",
                      "Enter verification code", "Assessment"):
            nodes = self.nodes([text])
            with self.assertRaises(ValueError, msg=text):
                formlearn.validate_plan(
                    {"steps": [{"do": "click", "index": 2}]}, nodes)

    def test_type_into_confirm_email_allowed_secret_refused(self):
        raw = [{"tag": "div", "parent": -1},
               {"tag": "label", "text": "Confirm email", "parent": 0},
               {"tag": "input", "type": "text", "parent": 0, "target": True}]
        nodes = formlearn.clean_nodes(raw)
        steps_out = formlearn.validate_plan(
            {"steps": [{"do": "type", "index": 2, "text": "ANSWER"}]}, nodes)
        self.assertEqual("type", steps_out[0]["do"])
        raw[2]["aria"] = {"aria-label": "Verification code"}
        nodes = formlearn.clean_nodes(raw)
        with self.assertRaises(ValueError):
            formlearn.validate_plan(
                {"steps": [{"do": "type", "index": 2, "text": "ANSWER"}]}, nodes)


class BlocksTests(unittest.TestCase):
    """H9 CAPTCHA regardless of field_count; H11 official route."""

    def test_captcha_wording_with_many_fields(self):
        kind = blocks.classify("Please complete the captcha to continue",
                               field_count=20)
        self.assertEqual("robot_check", kind)

    def test_official_employer_must_be_in_address(self):
        links = [{"href": "https://boards.greenhouse.io/otherco/jobs/1",
                  "text": "Northwind Senior Engineer apply"}]
        self.assertIsNone(blocks.detect_official(
            links, title="Senior Engineer", employer="Northwind"))
        links = [{"href": "https://boards.greenhouse.io/northwind/jobs/1",
                  "text": "Senior Engineer apply"}]
        got = blocks.detect_official(
            links, title="Senior Engineer", employer="Northwind")
        self.assertIsNotNone(got)

    def test_official_partial_title_refused(self):
        links = [{"href": "https://boards.greenhouse.io/northwind/jobs/1",
                  "text": "Engineer apply"}]
        self.assertIsNone(blocks.detect_official(
            links, title="Senior Engineer", employer="Northwind"))


class DocformsVariantTests(unittest.TestCase):
    """H12: docforms park variants incl. camelCase/snake_case."""

    def test_variants_park(self):
        for label in ("BankAccountNumber", "OTP_code", "I_Agree",
                      "DateOfBirth", "ConsentCheckbox", "SortCode",
                      "PassportNumber", "WorkSample", "terms of use"):
            self.assertTrue(docforms.park_reason(field(label)), label)
        self.assertEqual("", docforms.park_reason(field("Email")))

    def test_duplicate_labels_different_context_park(self):
        fields = [field("Email", section="You", id="a"),
                  field("Email", section="Referee", id="b")]
        with tempfile.TemporaryDirectory() as tmp:
            facts = screening.Facts(Path(tmp), {}, {}, "")
            answers, _report, parked = docforms._resolve_fields(fields, facts)
        self.assertEqual({}, answers)
        self.assertEqual({"a", "b"}, set(parked))


class MediumTests(unittest.TestCase):
    def test_m1_salary_fix_40k(self):
        self.assertEqual("40000", steps.fix_value("Salary", "40k"))
        self.assertEqual("40500", steps.fix_value("Salary", "40.5k"))

    def test_m2_same_value_strict(self):
        self.assertFalse(steps._same_value("alex@example.com",
                                           "alexexample.com"))
        self.assertFalse(steps._same_value("+44 7700 900123",
                                           "+33 7700 900123"))
        self.assertTrue(steps._same_value("07700 900123", "+44 7700 900123"))
        self.assertFalse(steps._same_value("01/02/2027", "2027-02-01"))
        self.assertTrue(steps._same_value("13/02/2027", "2027-02-13"))
        self.assertTrue(steps._same_value("£40,000", "40000"))

    def test_m3_graph_verdict_and_revisit(self):
        self.assertFalse(steps.graph_verdict(steps.new_graph())["filled_ok"])
        graph = steps.new_graph()
        steps.record_step(graph, url="https://x.example/1",
                          fields=[field("Email")],
                          dispositions={"Email": "parked-required"})
        steps.record_step(graph, url="https://x.example/1", fields=[],
                          dispositions={})
        self.assertFalse(steps.graph_verdict(graph)["filled_ok"])
        steps.record_step(graph, url="https://x.example/1",
                          fields=[field("Email")],
                          dispositions={"Email": "filled"})
        self.assertTrue(steps.graph_verdict(graph)["filled_ok"])

    def test_m4_amount_phone_country(self):
        self.assertEqual(40000, values.parse_amount("£40,000"))
        self.assertEqual(40000, values.parse_amount("40.000 €"))
        self.assertEqual(40500, values.parse_amount("40.5k"))
        self.assertEqual(40000, values.parse_amount("40.000,50"))
        self.assertIsNone(values.parse_amount("40k-50k"))
        self.assertIsNone(values.parse_amount("-40000"))
        self.assertEqual("92", values.dial_code("+923001234567"))
        self.assertEqual("Pakistan (+92)", values.country_option(
            ["Pakistan (+92)", "India (+91)"], "Pakistan"))
        self.assertIsNone(values.country_option(
            ["Pakistan", "Pakistan"], "Pakistan"))

    def test_m5_classify_traps(self):
        for label in ("Years of experience with Python",
                      "Previous employer", "Job city",
                      "Where is the role based?"):
            self.assertIsNone(understand.classify(label)[0], label)
            self.assertTrue(screening.classify_trap(label), label)
        self.assertIsNotNone(understand.classify(
            "Total years of experience")[0])

    def test_m9_download_consequential_labels(self):
        self.assertFalse(downloads.is_download_control(
            "Download and submit", download_attr=True))
        self.assertFalse(downloads.is_download_control(
            "Download and accept offer", download_attr=True))
        self.assertTrue(downloads.is_download_control(
            "Download confirmation", download_attr=True))
        self.assertFalse(downloads.is_download_control(
            "Download", href="javascript:alert(1)"))

    def test_m10_slot_sort_and_duration(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = adjacent.propose_slots(Path(tmp), [
                {"id": "late", "start": "2027-01-05T09:00:00",
                 "timezone": "Europe/London", "duration_minutes": 30},
                {"id": "early", "start": "2027-01-04T09:00:00",
                 "timezone": "Europe/London", "duration_minutes": 30},
            ], now=datetime(2027, 1, 1, tzinfo=timezone.utc))
            ids = [p["id"] for p in out["proposals"]]
            self.assertEqual(["early", "late"], ids)
        for bad in (-30, 0, 100000, 1.5, True):
            with self.assertRaises(ValueError, msg=str(bad)):
                adjacent._parse_slot({"start": "2027-01-04T09:00:00",
                                      "timezone": "Europe/London",
                                      "duration_minutes": bad})

    def test_m11_heal_verified_exact(self):
        self.assertTrue(heal.verified("Yes", "Yes"))
        self.assertFalse(heal.verified("Yes", "Yes, I agree"))
        self.assertFalse(heal.verified("Yes", "No", state_changed=True))
        self.assertTrue(heal.verified("Yes", "", state_changed=True))


class StructureWorkerrouteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        with transaction(self.folder, create=True):
            pass

    def test_m6_has_trait_quarantine(self):
        structure.note_trait(self.folder, "jobs.example.com", "upload_wait",
                             ok=True)
        structure.note_trait(self.folder, "jobs.example.com", "upload_wait",
                             ok=True)
        self.assertTrue(structure.has_trait(
            self.folder, "jobs.example.com", "upload_wait"))
        for _ in range(3):
            structure.note_trait(self.folder, "jobs.example.com",
                                 "upload_wait", ok=False)
        self.assertFalse(structure.has_trait(
            self.folder, "jobs.example.com", "upload_wait"))
        self.assertTrue(structure.trait_known(
            self.folder, "jobs.example.com", "upload_wait"))

    def test_m7_candidate_lesson_never_exportable(self):
        label = "Earliest release from current contract"
        structure.confirm_question(self.folder, label, "notice",
                                   host="jobs.example.com")
        structure.note_question(self.folder, label, "notice",
                                host="jobs.example.com", ok=True)
        structure.note_question(self.folder, label, "notice",
                                host="jobs.example.com", ok=True)
        structure.set_sharing(self.folder, True)
        pack = structure.export_pack(self.folder)
        self.assertEqual([], [e for e in pack["entries"]
                              if e["kind"] == "question_kind"])

    def test_m8_workerroute_host_exact_and_expiry(self):
        now = time.time()
        workerroute.note_warning(self.folder, "https://example.com/x",
                                 blocked=True, now=now)
        self.assertTrue(workerroute.walker_blocked(
            self.folder, "https://example.com/y", now=now + 60))
        self.assertFalse(workerroute.walker_blocked(
            self.folder, "https://example.com.evil.example/y", now=now + 60))
        self.assertFalse(workerroute.walker_blocked(
            self.folder, "https://evil-example.com/y", now=now + 60))
        expired = now + workerroute.WALKER_BLOCK_KEEP + 60
        self.assertFalse(workerroute.walker_blocked(
            self.folder, "https://example.com/y", now=expired))


class OptionMatchTests(unittest.TestCase):
    """H10 across Python matchers and JS source."""

    def test_yes_never_picks_long_consequential_option(self):
        options = ["Yes, I will require sponsorship", "No"]
        self.assertIsNone(forms.option_match(options, "Yes"))
        self.assertIsNone(screening.pick_option(options, "Yes"))
        self.assertIsNone(screening.yes_no(options, True))
        options = ["Yes, I agree to the terms", "No"]
        self.assertIsNone(forms.option_match(options, "Yes"))

    def test_exact_duplicates_park(self):
        self.assertIsNone(forms.option_match(["Yes", "Yes"], "Yes"))
        self.assertIsNone(screening.pick_option(["Yes", "Yes"], "Yes"))

    def test_js_best_option_parity_markers(self):
        for rel in ("extension/fill.js", "src/ja/web/fill.js"):
            text = (ROOT / rel).read_text("utf-8")
            self.assertIn("exact.length > 1", text, rel)
            self.assertIn("consequential", text, rel)
            self.assertIn("neverField", text, rel)
            self.assertIn("OP_PRESS_NEVER", text, rel)


if __name__ == "__main__":
    unittest.main()
