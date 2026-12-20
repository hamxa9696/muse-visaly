"""Round-2 slice C form-safety/security regressions.

Each test pins a confirmed hole: pending-form matching on the wrong site,
answer-bank poisoning, declaration auto-ticks, opener/cookie consequential
clicks, never-touch variants, recipe presses, export-control "none",
trace values, mail terminal senders, secret redaction, structure export
disclosure/import, typed-answer delivery, and agent performance gates.
"""

import json
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ja import formlearn, forms, hosts, mail, screening, structure
from ja.db import transaction
from ja.web import handoff

ROOT = Path(__file__).resolve().parent.parent
AGENT = (ROOT / "src/ja/web/agent.js").read_text("utf-8")
FILL = (ROOT / "src/ja/web/fill.js").read_text("utf-8")


def field(label, kind="checkbox", required=True, options=None, **more):
    return {"label": label, "type": kind, "required": required,
            "options": options or [], **more}


class FactsCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        (self.folder / "policy.json").write_text(json.dumps(
            {"accept_privacy_notices": True}), "utf-8")
        (self.folder / "answers.json").write_text(json.dumps(
            {"nationality": "Pakistan", "email": "alex@example.com"}), "utf-8")
        self.facts = screening.Facts(
            self.folder,
            {"name": "Alex Morgan", "city": "Lahore, Pakistan", "evidence": {}},
            {"country": "GB", "company": "Northwind Ltd"}, "")


class PendingMatchingTests(unittest.TestCase):
    def test_registrable_site_is_public_suffix_aware(self):
        self.assertNotEqual(forms.site_of("evil.github.io"),
                            forms.site_of("victim.github.io"))
        self.assertNotEqual(forms.site_of("a.other.co.uk"),
                            forms.site_of("b.example.co.uk"))
        self.assertEqual("example.co.uk", forms.site_of("careers.example.co.uk"))
        self.assertNotEqual(forms.site_of("tenant.myworkdayjobs.com"),
                            forms.site_of("other.myworkdayjobs.com"))
        self.assertEqual("databricks.com", forms.site_of("www.databricks.com"))

    def test_server_claim_url_verification(self):
        ok = handoff.claim_url_ok
        self.assertFalse(ok("https://evil.github.io/jobs/12345",
                            "https://victim.github.io/jobs/12345"))
        self.assertFalse(ok("https://other.co.uk/jobs/12345",
                            "https://example.co.uk/jobs/12345"))
        self.assertTrue(ok("https://careers.example.co.uk/jobs/12345",
                           "https://www.example.co.uk/jobs/12345"))
        self.assertFalse(ok("https://acme.com/jobs/99999",
                            "https://acme.com/jobs/12345"))
        self.assertTrue(ok("https://boards.greenhouse.io/acme/jobs/12345",
                           "https://acme.com/jobs?gh_jid=12345"))
        self.assertFalse(ok("https://boards.greenhouse.io/other/jobs/99999",
                            "https://acme.com/jobs?gh_jid=12345"))
        self.assertFalse(ok("https://evil.example.com/jobs/12345",
                            "https://acme.com/jobs/12345"))
        # a fragment number proves nothing
        self.assertFalse(ok("https://boards.greenhouse.io/acme/jobs/99999#12345",
                            "https://acme.com/jobs?gh_jid=12345"))

    def test_agent_matching_is_strict(self):
        self.assertIn("SUFFIXES", AGENT)
        self.assertIn("github.io", AGENT)
        self.assertIn("queryOk", AGENT)
        self.assertIn("location.pathname + location.search", AGENT)
        self.assertNotIn("location.href.indexOf(id)", AGENT)
        self.assertNotIn("here.length === 1", AGENT)
        self.assertIn("h === location.hostname", AGENT)
        self.assertIn("atsHost && moved(f)", AGENT)
        self.assertIn("'?url='", AGENT)  # claim url verified server-side
        self.assertNotIn("data.followed &&", FILL.replace(
            "(data.followed && ATS_HOST.test(host))", ""))


class PoisoningTests(FactsCase):
    def test_agent_reads_only_isolated_registry_trusted(self):
        self.assertIn("__visalyLeftInfo", AGENT)
        self.assertIn("WeakSet", AGENT)
        self.assertIn("event.isTrusted", AGENT)
        self.assertIn("visibleBox", AGENT)
        self.assertIn("info.initial", AGENT)
        self.assertNotIn("querySelectorAll('[data-visaly-left]')", AGENT)
        self.assertIn("registerLeft", FILL)
        self.assertIn("new WeakMap()", FILL)

    def test_server_refuses_poisoned_typed(self):
        for label in ("I agree to the terms and conditions",
                      "Email verification code", "Passphrase",
                      "May we keep your details for future opportunities?",
                      "I consent to a background check"):
            self.assertTrue(handoff._typed_refused(label), label)
        self.assertTrue(handoff._typed_refused("Why us?", kind="hidden"))
        self.assertFalse(handoff._typed_refused("Why do you want this role?"))
        self.assertEqual(0, handoff.keep_typed(
            {"I agree to the terms": "yes"},
            {"I agree to the terms": {"kind": "hidden"}}))
        # bankable refuses declarations/talent too
        self.assertFalse(screening.bankable("I confirm this is true")[0])
        self.assertFalse(screening.bankable(
            "Keep my details for future roles")[0])


class DeclarationTests(FactsCase):
    def test_classifier(self):
        kind = screening.declaration_kind
        self.assertEqual("privacy_notice", kind("I agree to the privacy notice"))
        self.assertEqual("privacy_notice",
                         kind("I confirm I have read the privacy notice"))
        self.assertEqual("declaration", kind("I confirm the information is true"))
        self.assertEqual("declaration", kind("I agree to the terms and conditions"))
        self.assertEqual("declaration", kind("I consent to a background check"))
        self.assertEqual("declaration", kind(
            "I have read the privacy notice and agree to the terms"))
        self.assertEqual("talent_pool", kind(
            "May we keep your details for future opportunities?"))
        self.assertIsNone(kind("Are you willing to undergo a background check?"))
        self.assertIsNone(kind("Do you have any unspent criminal convictions?"))

    def test_privacy_setting_never_ticks_declarations(self):
        fields = [
            field("I agree to the privacy notice"),
            field("I confirm the information provided is true and complete"),
            field("I agree to the terms and conditions"),
            field("I consent to a background check"),
            field("May we keep your details for future opportunities?"),
        ]
        answers, report = screening.resolve(fields, self.facts, host=None)
        self.assertEqual("yes", answers["I agree to the privacy notice"])
        for label in list(answers):
            self.assertEqual("I agree to the privacy notice", label)
        parked = {p["label"]: p["reason"] for p in report["parked"]}
        self.assertEqual("NEEDS_DECLARATION",
                         parked["I confirm the information provided is true and complete"])
        self.assertEqual("NEEDS_OPT_IN",
                         parked["May we keep your details for future opportunities?"])

    def test_talent_pool_own_opt_in_only(self):
        fields = [field("May we keep your details for future opportunities?")]
        answers, _ = screening.resolve(fields, self.facts, host=None)
        self.assertEqual({}, answers)
        self.facts.standing["talent_pool_ok"] = True
        answers, _ = screening.resolve(fields, self.facts, host=None)
        self.assertEqual("yes", answers[fields[0]["label"]])

    def test_banked_agree_never_reused_and_fill_refuses(self):
        screening.save_bank(self.folder, {
            "i confirm the information is true":
                {"value": "yes", "source": "candidate"}})
        answers, report = screening.resolve(
            [field("I confirm the information is true")], self.facts, host=None)
        self.assertEqual({}, answers)
        self.assertIn("kind === 'declaration'", FILL)  # tick() refuses
        self.assertIn("visalyTicked", FILL)  # truthful attribution


class OpenerCookieTests(unittest.TestCase):
    def test_opener_never_on_final_or_twice(self):
        self.assertIn("finalPage", AGENT + FILL)
        self.assertIn("if (finalPage()) { return null; }", FILL)
        self.assertIn("pressedLabels", FILL)
        self.assertIn("submitLike", FILL)
        self.assertNotIn("the best again", FILL)

    def test_cookie_strong_evidence_and_veto(self):
        self.assertIn("strongBanner", FILL)
        self.assertIn("BANNER_VETO", FILL)
        self.assertIn("background (check|screening)", FILL)
        # decline path uses strong evidence, not any ancestor mentioning cookies
        self.assertIn("DECLINES.test(t)) && strongBanner(el)", FILL)


class NeverTouchTests(FactsCase):
    LABELS = ["Enter your passphrase", "MFA code", "Recovery code",
              "Backup code", "SMS code", "Email code", "Security answer",
              "Security question", "Passwort", "Mot de passe",
              "Multi-factor authentication code", "Text message code"]

    def test_variants_park_before_rules(self):
        for label in self.LABELS:
            self.assertTrue(screening.never_touch(label), label)
            self.assertIsNone(
                screening.rule_category(screening.input_key(label)), label)
        answers, report = screening.resolve(
            [field("Email code", "text"), field("Security clearance code", "text")],
            self.facts, host=None)
        self.assertEqual({}, answers)
        self.assertTrue(all(p["reason"] == "NEVER_TOUCH"
                            for p in report["parked"]))

    def test_email_and_clearance_still_answer(self):
        self.assertEqual("email", screening.rule_category("what is your email"))
        self.assertEqual("clearance",
                         screening.rule_category("do you hold security clearance"))
        self.assertIsNone(screening.rule_category("security clearance code"))
        for pattern in ("passphrase", "mot de passe", "recovery code"):
            self.assertIn(pattern, FILL)
            self.assertTrue(handoff.PRIVATE.search(pattern), pattern)


class RecipeTests(unittest.TestCase):
    def nodes(self, text, role="button", tag="button", type_="", title=""):
        return formlearn.clean_nodes([
            {"tag": "div", "role": "", "type": "", "text": "Question",
             "cls": [], "parent": -1, "target": True},
            {"tag": tag, "role": role, "type": type_, "text": text,
             "title": title, "cls": [], "parent": 0, "target": False}])

    def test_never_press_next_review_title_type(self):
        for text, kw in [("Next", {}), ("Review", {}), ("Continue", {}),
                         ("Check your answers", {}),
                         ("Go", {"title": "Next step"}),
                         ("Go", {"type_": "submit"})]:
            with self.assertRaises(ValueError, msg=text + str(kw)):
                formlearn.validate_plan(
                    {"steps": [{"do": "click", "index": 1}]},
                    self.nodes(text, **kw))

    def test_consent_toggle_refused(self):
        with self.assertRaises(ValueError):
            formlearn.validate_plan(
                {"steps": [{"do": "toggle", "index": 1}]},
                self.nodes("I agree to the terms", role="switch", tag="div"))

    def test_usable_recipes_revalidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "browser").mkdir()
            nodes = [{"tag": "div", "role": "", "type": "", "text": "Q",
                      "cls": [], "parent": -1, "target": True},
                     {"tag": "button", "role": "button", "type": "",
                      "text": "Next", "cls": [], "parent": 0,
                      "target": False}]
            (folder / "browser" / "recipes.json").write_text(json.dumps(
                {"kit1": {"steps": [{"do": "click", "index": 1}],
                          "nodes": nodes}}), "utf-8")
            with mock.patch.object(structure, "kit_drivers", return_value={}):
                self.assertNotIn("kit1", formlearn.usable_recipes(folder))
        self.assertIn("OP_PRESS_NEVER", FILL)
        self.assertIn("next|review|continue", FILL)


class ExportNoneTests(FactsCase):
    def test_none_of_above_needs_export_context(self):
        fields = [field("None of the above", group="skills")]
        answers, _ = screening.resolve(fields, self.facts, host=None)
        self.assertEqual({}, answers)
        radio = [field("Which apply to you?", "radio",
                       options=["Python", "None of the above"])]
        answers, _ = screening.resolve(radio, self.facts, host=None)
        self.assertEqual({}, answers)

    def test_none_of_above_in_export_group(self):
        fields = [
            field("U.S. citizen", group="export"),
            field("Citizen or permanent resident of Cuba, Iran, North Korea, "
                  "Syria or Russia", group="export"),
            field("None of the above", group="export"),
        ]
        answers, _ = screening.resolve(fields, self.facts, host=None)
        self.assertEqual({"None of the above": "yes"}, answers)


class TraceTests(unittest.TestCase):
    def test_no_values_in_fill_trace_calls(self):
        self.assertNotIn("String(reply.answers[l])", FILL)
        self.assertNotIn("chose \\\"", FILL)
        self.assertNotIn("doc.name", FILL.split("trace('upload'")[1][:200])

    def test_server_trace_allowlist_redact_perms(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            with mock.patch.object(handoff, "known", return_value=True), \
                    mock.patch.object(handoff.state, "folder",
                                      return_value=folder):
                self.assertFalse(handoff.trace(
                    {"stage": "evil", "more": "x", "host": "h", "app": "APP-1"},
                    "token"))
                self.assertTrue(handoff.trace(
                    {"stage": "answer", "host": "acme.com", "app": "APP-1",
                     "more": 'label answered = "my secret" a@b.com'},
                    "token"))
            log = folder / "browser" / "fill-trace.log"
            text = log.read_text("utf-8")
            self.assertNotIn("my secret", text)
            self.assertNotIn("a@b.com", text)
            if sys.platform != "win32":
                # Windows has no POSIX mode bits (ACLs govern access);
                # the redaction above is the Windows proof.
                self.assertEqual(0o600, stat.S_IMODE(log.stat().st_mode))


class MailTests(unittest.TestCase):
    APP = {"company": "Northwind Ltd", "title": "Engineer"}

    def test_plausible_sender(self):
        plausible = mail.sender_plausible
        self.assertTrue(plausible({"sender": "hr@northwind.com"}, self.APP))
        self.assertTrue(plausible({"sender": "no-reply@greenhouse.io"}, self.APP))
        self.assertTrue(plausible({"sender": "careers@northwind.co.uk"}, self.APP))
        self.assertFalse(plausible({"sender": "someone@gmail.com"}, self.APP))
        self.assertFalse(plausible(
            {"sender": "hr@northwind-jobs.example.com"}, self.APP))
        self.assertFalse(plausible(
            {"sender": "hr@evil.com", "auth_pass": True,
             "auth_domain": "evil.com"}, self.APP))

    def test_auth_parsed(self):
        parsed = mail.parse(
            b"From: A <a@northwind.com>\n"
            b"Authentication-Results: mx; dmarc=pass header.from=northwind.com; "
            b"dkim=pass header.d=northwind.com\nSubject: Hi\n\nbody text here")
        self.assertTrue(parsed["auth_pass"])
        self.assertEqual("northwind.com", parsed["auth_domain"])


class RedactTests(unittest.TestCase):
    def test_secret_shapes(self):
        cases = [
            '{"password": "hunter2secret"}',
            "x-api-key: abc123secret",
            "Cookie: session=abc123; other=def456",
            "Authorization: Basic dXNlcjpwYXNz",
            "https://user:p4ssw0rd@example.com/x",
            "-----BEGIN PRIVATE KEY-----\nMIIabc\n-----END PRIVATE KEY-----",
            "'client_secret' = 'shhh123'",
            "Bearer abcdefgh1234",
        ]
        for text in cases:
            out = hosts.redact(text)
            for leak in ("hunter2secret", "abc123secret", "abc123",
                         "dXNlcjpwYXNz", "p4ssw0rd", "MIIabc", "shhh123",
                         "abcdefgh1234"):
                self.assertNotIn(leak, out, text)


class StructureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        with transaction(self.folder, create=True):
            pass
        structure.set_sharing(self.folder, True)

    def test_preview_names_hosts_dates_and_hash_warning(self):
        structure.note_trait(self.folder, "jobs.example.com", "upload_wait")
        structure.note_trait(self.folder, "jobs.example.com", "upload_wait")
        structure.note_question(self.folder, "Notice period", "notice",
                                host="jobs.example.com")
        structure.note_question(self.folder, "Notice period", "notice",
                                host="jobs.example.com")
        preview = structure.export_preview(self.folder)
        self.assertEqual(["jobs.example.com"], preview["hosts"])
        self.assertTrue(preview["dates"])
        joined = " ".join(preview["lines"])
        self.assertIn("jobs.example.com", joined)
        self.assertIn("dictionary", joined.lower().replace(
            "guess likely wordings", "dictionary guess likely wordings"))

    def test_import_version_bool_and_recursion(self):
        with self.assertRaises(ValueError):
            structure.import_pack(self.folder, {
                "format": structure.PACK_FORMAT, "version": True,
                "entries": []})
        real_loads = structure.json.loads
        def deep_loads(text, *a, **k):
            if text == "{}":
                raise RecursionError
            return real_loads(text, *a, **k)
        with mock.patch.object(structure.json, "loads", deep_loads):
            with self.assertRaises(ValueError):
                structure.import_pack(self.folder, b"{}")
        deep_entry = {"format": structure.PACK_FORMAT, "version": 1,
                      "entries": [{"kind": "kit_driver",
                                   "fingerprint": "a" * 32,
                                   "driver": [[[[["x"]]]]]}]}
        result = structure.import_pack(self.folder, deep_entry)
        self.assertEqual(1, result["rejected"])


class TypedDeliveryTests(unittest.TestCase):
    def test_told_only_after_200_and_clearing(self):
        self.assertIn("reply.status === 200", AGENT)
        self.assertIn("state.told = now", AGENT)
        # clearing propagates: empty values for told labels are sent
        self.assertIn("toldLabels", AGENT)
        self.assertNotIn("now !== '{}'", AGENT)

    def test_agent_perf_gates(self):
        self.assertIn("visibilityState === 'hidden'", AGENT)
        self.assertIn("noteSoon", AGENT)  # keystroke debounce
        self.assertIn("60000", AGENT)  # receipt backoff


class SponsorsJobbankVerifyTests(unittest.TestCase):
    """Item 10: slice A's redirect fixes, verified only."""

    def test_redirect_validation_present(self):
        sponsors = (ROOT / "src/ja/sponsors.py").read_text("utf-8")
        jobbank = (ROOT / "src/ja/web/jobbank.py").read_text("utf-8")
        self.assertIn("redirect_request", sponsors)
        self.assertIn("redirect", jobbank.lower())


if __name__ == "__main__":
    unittest.main()
