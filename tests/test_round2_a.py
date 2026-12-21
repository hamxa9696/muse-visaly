"""Round-2 slice A backend robustness regressions.

Each test pins a confirmed bug: invented salaries, wrong-place option
picks, Unicode folding, DST slots, corrupt stored state crashing, SSRF
redirect hops, kb.yaml expansion, and corrupt policy stamps.
"""

import io
import json
import math
import sqlite3
import tempfile
import unittest
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from ja import adjacent, db, infer, portal, release, routes, screening, sponsors, values
from ja.web import autofill, daily, firstrun, inbox, jobbank, vault
from ja.writer import kb as kbmod


class ParseAmountTests(unittest.TestCase):
    def test_invented_salaries_are_none(self):
        for text in ("£40,000.999", "40 to 50k", "1e6", "40k5",
                     "999999999999", "100000001", "40k-50k", "-40000",
                     "salary 40000 please", "4 0 0 0 0"):
            self.assertIsNone(values.parse_amount(text), text)

    def test_real_amounts_still_parse(self):
        self.assertEqual(500, values.parse_amount(".5k"))
        self.assertEqual(500, values.parse_amount("0.5k"))
        self.assertEqual(40000, values.parse_amount("£40,000"))
        self.assertEqual(40000, values.parse_amount("40.000 €"))
        self.assertEqual(40000, values.parse_amount("40,000.00"))
        self.assertEqual(40000, values.parse_amount("40.000,50"))
        self.assertEqual(40500, values.parse_amount("40.5k"))
        self.assertEqual(1200000, values.parse_amount("1.2m"))
        self.assertEqual(100_000_000, values.parse_amount("100000000"))
        self.assertIsNone(values.parse_amount(True))
        self.assertIsNone(values.parse_amount(math.nan))
        self.assertIsNone(values.parse_amount(math.inf))


class RoutesSalaryTests(unittest.TestCase):
    def test_seven_plus_digits_not_truncated(self):
        self.assertEqual((1234567.0, "GBP"), routes.salary("£1234567 per year"))
        self.assertEqual((1234567.0, "GBP"), routes.salary("£1,234,567 per year"))

    def test_decimal_hourly_and_monthly(self):
        self.assertEqual((25.50 * 1950, "USD"), routes.salary("$25.50 per hour"))
        self.assertEqual((15.50 * 1950, "GBP"), routes.salary("£15.50 an hour"))
        self.assertEqual((4357.50 * 12, "EUR"), routes.salary("€4,357.50 per month"))

    def test_reversed_range_takes_max(self):
        self.assertEqual((50000.0, "GBP"), routes.salary("£50k to £40k per year"))

    def test_bare_dollar_needs_canadian_context_for_cad(self):
        self.assertEqual((60000.0, "USD"), routes.salary("$60,000 per year"))
        self.assertEqual((60000.0, "CAD"), routes.salary("$60,000 CAD per year"))
        self.assertEqual((60000.0, "CAD"), routes.salary("CA$60,000 per year"))
        self.assertEqual((60000.0, "CAD"),
                         routes.salary("Toronto, Canada. Salary $60,000 per year"))


class PickOptionTests(unittest.TestCase):
    def test_wrong_place_substrings_never_pick(self):
        self.assertIsNone(screening.pick_option(["Londonderry", "Paris"], "London"))
        self.assertIsNone(screening.pick_option(["New York", "Boston"], "York"))
        self.assertEqual("London, United Kingdom",
                         screening.pick_option(["London, United Kingdom"], "London"))
        self.assertEqual("York, England",
                         screening.pick_option(["York, England"], "York"))

    def test_empty_keys_match_nothing(self):
        self.assertIsNone(screening.pick_option(["—", "Paris"], "London"))
        self.assertIsNone(screening.pick_option(["Paris"], "—"))
        self.assertIsNone(screening.pick_option(["Paris"], ""))
        self.assertEqual("Pakistan +92",
                         screening.pick_option(["Guyana +592", "Pakistan +92"], "+92"))


class CountryOptionTests(unittest.TestCase):
    def test_uk_never_picks_a_constituent(self):
        self.assertIsNone(values.country_option(["England", "Scotland"], "UK"))
        self.assertEqual("United Kingdom",
                         values.country_option(["United Kingdom"], "England"))

    def test_native_names_match(self):
        self.assertEqual("España", values.country_option(["España", "France"], "Spain"))
        self.assertEqual("Spain", values.country_option(["Spain"], "España"))


class UnicodeFoldingTests(unittest.TestCase):
    def test_non_decomposing_letters_fold(self):
        for raw, folded in (("Łódź", "lodz"), ("Ødegård", "odegard"),
                            ("Æsop", "aesop"), ("Œuvre", "oeuvre"),
                            ("Đorđe", "dorde"), ("Þór", "thor"),
                            ("Ðavíð", "david")):
            self.assertEqual(folded, portal.input_key(raw), raw)
            self.assertEqual(folded, sponsors.fold(raw), raw)
            self.assertEqual(folded, sponsors.core(raw + " Ltd"), raw)
            self.assertEqual(folded, firstrun.slug(raw), raw)

    def test_slug_collision_fallback_is_distinct(self):
        self.assertNotEqual(firstrun.slug("王小明"), firstrun.slug("李雷"))
        self.assertEqual(firstrun.slug("王小明"), firstrun.slug("王小明"))
        self.assertTrue(firstrun.slug("王小明").startswith("candidate-"))


class PhoneTests(unittest.TestCase):
    def test_italy_national_keeps_exactly_one_zero(self):
        self.assertEqual("0612345678", values.format_phone(
            "+39 06 12345678", country="IT", national_only=True))
        self.assertEqual("0612345678", values.format_phone(
            "0039 06 12345678", country="IT", national_only=True))

    def test_us_trunk_zero_stripped(self):
        self.assertEqual("+1 2125 550123", values.format_phone(
            "+1 02125550123", country="US"))
        self.assertEqual("2125550123", values.format_phone(
            "02125550123", country="US", national_only=True))

    def test_implausible_length_untouched(self):
        self.assertEqual("+44 123", values.format_phone("+44 123", country="GB"))
        self.assertEqual("+44 770090012345", values.format_phone(
            "+44 770090012345", country="GB"))


class AdjacentTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        adjacent.set_preferences(self.folder, {
            "timezone": "Europe/London", "windows": [],
            "blackout_dates": ["2027-1-5"], "min_notice_hours": 0})

    def test_dst_gap_and_ambiguous_slots_refused(self):
        out = adjacent.propose_slots(self.folder, [
            {"id": "gap", "start": "2027-03-28T01:30:00",
             "timezone": "Europe/London"},
            {"id": "amb", "start": "2027-10-31T01:30:00",
             "timezone": "Europe/London"},
            {"id": "ok", "start": "2027-06-01T10:00:00",
             "timezone": "Europe/London"},
        ], now=datetime(2027, 1, 1, tzinfo=timezone.utc))
        self.assertEqual(["ok"], [p["id"] for p in out["proposals"]])
        whys = {r["id"]: r["why"] for r in out["refused"]}
        self.assertIn("clocks skip", whys["gap"])
        self.assertIn("happens twice", whys["amb"])

    def test_malformed_and_huge_slots_refused_not_crash(self):
        out = adjacent.propose_slots(self.folder, [
            "junk", None, 42,
            {"id": "huge", "start": "9999-12-31T23:00:00+00:00", "minutes": 1440},
            {"id": "nan", "start": "2027-06-01T10:00:00",
             "timezone": "Europe/London", "minutes": math.nan},
            {"id": "inf", "start": "2027-06-01T10:00:00",
             "timezone": "Europe/London", "minutes": math.inf},
        ], now=datetime(2027, 1, 1, tzinfo=timezone.utc))
        self.assertEqual([], out["proposals"])
        self.assertEqual(6, len(out["refused"]))
        self.assertEqual([], adjacent.propose_slots(self.folder, "junk")["proposals"])

    def test_bad_preferences_raise_plainly(self):
        for raw in ({"min_notice_hours": math.nan},
                    {"min_notice_hours": math.inf},
                    {"min_notice_hours": True},
                    {"windows": [{"days": [True], "start": "09:00", "end": "17:00"}]},
                    {"windows": "x"}, {"windows": [42]},
                    {"blackout_dates": "2027-01-05"}, "junk"):
            with self.assertRaises(ValueError, msg=repr(raw)):
                adjacent.validate_preferences(raw)

    def test_blackout_date_normalised(self):
        self.assertEqual(["2027-01-05"],
                         adjacent.preferences(self.folder)["blackout_dates"])
        out = adjacent.propose_slots(self.folder, [
            {"id": "b", "start": "2027-01-05T10:00:00",
             "timezone": "Europe/London"}],
            now=datetime(2027, 1, 1, tzinfo=timezone.utc))
        self.assertEqual([], out["proposals"])


class InferTests(unittest.TestCase):
    def test_corrupt_expiry_does_not_crash_or_authorise(self):
        folder = Path(tempfile.mkdtemp())
        (folder / "inference.json").write_text(json.dumps({"facts": {
            "citizenships": ["PK"], "residence_country": "PK",
            "permits": [{"country": "AE", "kind": "work permit",
                         "expiry": "not-a-date", "work_allowed": True}]}}))
        state = infer.state(folder)  # must not raise
        self.assertFalse(state["work_matrix"]["AE"]["authorised"])
        infer.usable(folder)  # must not raise
        with self.assertRaises(ValueError):
            infer.record_facts(folder, {"permits": [
                {"country": "AE", "expiry": "junk"}]})

    def test_no_permits_plus_permit_is_a_contradiction(self):
        result = infer.infer({
            "citizenships": ["PK"], "residence_country": "PK",
            "no_permits_elsewhere": True,
            "permits": [{"country": "AE", "expiry": "2030-01-01",
                         "work_allowed": True}]})
        self.assertTrue(result["contradictions"])
        keys = {i["key"] for i in result["inferences"]}
        self.assertNotIn("needs_sponsorship.default", keys)
        self.assertNotIn("work_authorisation.default", keys)


class ScreeningCorruptTests(unittest.TestCase):
    def test_load_bank_corrupt(self):
        folder = Path(tempfile.mkdtemp())
        (folder / screening.BANK_FILE).write_text("{not json")
        self.assertEqual({}, screening.load_bank(folder))
        (folder / screening.BANK_FILE).write_text('["a", "list"]')
        self.assertEqual({}, screening.load_bank(folder))
        (folder / screening.BANK_FILE).write_text(json.dumps(
            {"Q?": {"value": "Yes"}, "bad": "nope", "bad2": {"value": {"x": 1}}}))
        self.assertEqual({"Q?": {"value": "Yes"}}, screening.load_bank(folder))

    def test_facts_corrupt_json(self):
        folder = Path(tempfile.mkdtemp())
        (folder / "answers.json").write_text("{broken")
        (folder / "policy.json").write_text('["not", "a", "dict"]')
        sources = folder / "onboarding" / "sources"
        sources.mkdir(parents=True)
        (sources / "onboarding-answers.json").write_text("42")
        facts = screening.Facts(folder, {}, {})
        self.assertEqual({}, facts.standing)
        self.assertEqual({}, facts.settings)
        self.assertEqual({}, facts.onboarding)


class DbTests(unittest.TestCase):
    def make(self, setup):
        folder = Path(tempfile.mkdtemp())
        if setup is None:
            (folder / "profile.db").write_bytes(b"not a database at all, really")
        else:
            connection = sqlite3.connect(folder / "profile.db")
            setup(connection)
            connection.commit()
            connection.close()
        return folder

    def test_partial_v17_is_not_healthy_and_transaction_refuses(self):
        folder = self.make(lambda c: c.execute("PRAGMA user_version = 17"))
        self.assertFalse(release.healthy(folder))
        with self.assertRaises(ValueError):
            with db.transaction(folder):
                pass

    def test_negative_version_refused_plainly(self):
        folder = self.make(lambda c: c.execute("PRAGMA user_version = -1"))
        self.assertFalse(release.healthy(folder))
        with self.assertRaises(ValueError):
            with db.transaction(folder):
                pass

    def test_garbage_is_plain_value_error(self):
        folder = self.make(None)
        self.assertFalse(release.healthy(folder))
        with self.assertRaises(ValueError) as caught:
            with db.transaction(folder):
                pass
        self.assertNotIsInstance(caught.exception, sqlite3.DatabaseError)


def make_xlsx(rows):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as book:
        book.writestr(
            "xl/sharedStrings.xml",
            '<sst xmlns="http://schemas.openxmlformats.org/'
            'spreadsheetml/2006/main"><si><t>Acme</t></si></sst>')
        book.writestr(
            "xl/worksheets/sheet1.xml",
            '<worksheet xmlns="http://schemas.openxmlformats.org/'
            'spreadsheetml/2006/main"><sheetData>' + rows +
            "</sheetData></worksheet>")
    return buffer.getvalue()


class SponsorsTests(unittest.TestCase):
    def test_shared_string_index_bounds(self):
        rows = ('<row><c r="A1" t="s"><v>0</v></c></row>'
                '<row><c r="A2" t="s"><v>99</v></c></row>'
                '<row><c r="A3" t="s"><v>-1</v></c></row>'
                '<row><c r="A4" t="s"><v>junk</v></c></row>'
                '<row><c t="s"><v>0</v></c></row>')
        self.assertEqual([{"A": "Acme"}, {"A": ""}, {"A": ""}, {"A": ""}, {}],
                         list(sponsors.xlsx_rows(make_xlsx(rows))))
        with self.assertRaises(ValueError):
            list(sponsors.xlsx_rows(b"not a zip"))

    def test_parse_ie_comma_total(self):
        rows = "".join(
            f'<row><c r="A{i}" t="inlineStr"><is><t>Company {i}</t></is></c>'
            f'<c r="M{i}"><v>1,234</v></c></row>' for i in range(1005))
        parsed = sponsors.parse_ie(make_xlsx(rows))
        self.assertEqual(1234, parsed[0]["permits"])

    def test_parse_import_delimiter_encoding_nul_name_cap(self):
        folder = Path(tempfile.mkdtemp())
        path = folder / "list.csv"
        path.write_bytes(
            "Employer;City\nCafé Müller GmbH;Berlin\n".encode("cp1252")
            + b"Bad\x00Name;X\n"
            + b"\n".join(b"Company %d;Y" % i for i in range(6)))
        names = [r["name"] for r in sponsors.parse_import(path, "FI-CERT")]
        self.assertIn("Café Müller GmbH", names)
        self.assertIn("BadName", names)
        long_path = folder / "long.txt"
        long_path.write_text("\n".join(["X" * 5000]
                                       + [f"Company {i}" for i in range(6)]))
        self.assertTrue(all(len(r["name"]) <= 300
                            for r in sponsors.parse_import(long_path, "FI-CERT")))

    def test_redirect_hops_validated(self):
        handler = sponsors._RegisterRedirect()
        request = urllib.request.Request("https://www.gov.uk/register.csv")
        for url in ("https://127.0.0.1/admin", "http://www.gov.uk/x",
                    "https://evil.example/x"):
            with self.assertRaises(ValueError, msg=url):
                handler.redirect_request(request, None, 302, "Found", {}, url)
        ok = handler.redirect_request(
            request, None, 302, "Found", {},
            "https://assets.publishing.service.gov.uk/x")
        self.assertEqual("https://assets.publishing.service.gov.uk/x", ok.full_url)


class JobbankTests(unittest.TestCase):
    def test_get_goes_through_netguard_and_checks_final_host(self):
        with mock.patch.object(jobbank, "DELAY", 0), \
                mock.patch.object(jobbank.netguard, "fetch_bytes",
                                  return_value=("https://www.jobbank.gc.ca/x",
                                                b"hello")) as fetch:
            self.assertEqual("hello", jobbank._get("https://www.jobbank.gc.ca/x"))
            fetch.assert_called_once()
        with mock.patch.object(jobbank, "DELAY", 0), \
                mock.patch.object(jobbank.netguard, "fetch_bytes",
                                  return_value=("https://evil.example/x", b"hi")):
            with self.assertRaises(ValueError):
                jobbank._get("https://www.jobbank.gc.ca/x")


class KbCapTests(unittest.TestCase):
    def test_anchor_bomb_and_size_cap(self):
        bomb = 'a: &a ["lol","lol","lol","lol","lol","lol","lol","lol","lol"]\n'
        previous = "a"
        for i in range(1, 9):
            bomb += f"b{i}: &b{i} [" + ", ".join([f"*{previous}"] * 9) + "]\n"
            previous = f"b{i}"
        with self.assertRaises(ValueError):
            kbmod.parse_capped(bomb)
        with self.assertRaises(ValueError):
            kbmod.parse_capped("x: " + "y" * (kbmod.MAX_KB_BYTES + 1))
        self.assertEqual({"a": 1}, kbmod.parse_capped("a: 1\n"))

    def test_vault_and_firstrun_read_capped(self):
        folder = Path(tempfile.mkdtemp())
        (folder / "writer").mkdir()
        (folder / "writer" / "kb.yaml").write_text("x: " + "y" * 5_000_001)
        self.assertEqual("missing", firstrun.knowledge_state(folder))
        with mock.patch.object(vault.state, "folder", return_value=folder):
            self.assertEqual({}, vault._kb())


class AutofillSalaryTests(unittest.TestCase):
    GOOD = {"estimates": [{"country": "GB", "currency": "GBP", "low": 40000,
                           "typical": 50000, "high": 60000}],
            "floor": {"USD": 45000}, "sources": ["x"]}

    def test_zero_floor_and_sub_one_estimate_rejected(self):
        with self.assertRaises(ValueError):
            autofill.check_salary({**self.GOOD, "floor": {"USD": 0.4}}, {"GB"})
        with self.assertRaises(ValueError):
            autofill.check_salary(
                {**self.GOOD, "estimates": [{"country": "GB", "currency": "GBP",
                                             "low": 0.4, "typical": 0.5,
                                             "high": 0.6}]}, {"GB"})
        out = autofill.check_salary(self.GOOD, {"GB"})
        self.assertTrue(all(v >= 1 for v in out["floor"].values()))


class FirstrunTests(unittest.TestCase):
    def test_list_type_safety(self):
        self.assertEqual([], firstrun._list(42))
        self.assertEqual([], firstrun._list({"a": 1}))
        self.assertEqual(["a", "b"], firstrun._list("a, b"))
        self.assertEqual(["a"], firstrun._list(["a", 42, None, ["b"]]))

    def answers(self, folder, body):
        with mock.patch.object(firstrun, "current", return_value=("alex", folder)), \
                mock.patch.object(firstrun, "status", return_value={}), \
                mock.patch.object(firstrun.onboard, "record_answers"), \
                mock.patch("ja.web.fresh.save"), \
                mock.patch("ja.web.autofill.apply_standing"):
            return firstrun.answers(body)

    def test_salary_superscript_and_earliest_start(self):
        folder = Path(tempfile.mkdtemp())
        body = {"languages": [{"code": "en", "level": "C1"}],
                "target_countries": ["GB"], "role_families": ["project_delivery"],
                "city": "London", "salary_floor": {"GBP": "²", "EUR": "50000"},
                "earliest_start": "2027-02-01"}
        # bit82 F2: an invalid salary is a plain error, never silently
        # dropped while the rest saves.
        with self.assertRaisesRegex(ValueError, "salary"):
            self.answers(folder, body)
        body = {**body, "salary_floor": {"EUR": "50000"}}
        self.answers(folder, body)
        saved = json.loads((folder / "onboarding" / "setup-answers.json")
                           .read_text("utf-8"))
        self.assertEqual({"EUR": 50000}, saved["salary_floor"])
        self.assertEqual("2027-02-01", saved["earliest_start"])
        with self.assertRaises(ValueError):
            self.answers(folder, {**body, "earliest_start": "next Monday"})
        with self.assertRaises(ValueError):
            self.answers(folder, {**body, "earliest_start": "2027-02-30"})


class PolicyStampTests(unittest.TestCase):
    def folder_with(self, dashboard):
        folder = Path(tempfile.mkdtemp())
        (folder / "policy.json").write_text(json.dumps(
            {"submission": {"mode": "review"}, "dashboard": dashboard}))
        return folder

    def test_daily_corrupt_stamps(self):
        for dashboard in ({"daily_search": {"last": "junk", "on": True}},
                          {"daily_search": {"last": 42}},
                          {"daily_search": "junk"}, "junk"):
            folder = self.folder_with(dashboard)
            settings = daily.settings(folder)
            self.assertIsNone(settings["last"], dashboard)
            self.assertTrue(settings["on"])
        folder = self.folder_with(
            {"daily_search": {"last": "2027-01-01T00:00:00", "on": "false"}})
        self.assertEqual("2027-01-01T00:00:00+00:00",
                         daily.settings(folder)["last"])  # naive read as UTC

    def test_daily_due_and_wait_with_corrupt_stamp(self):
        folder = self.folder_with({"daily_search": {"last": "2999-01-01T00:00:00+00:00"}})
        with mock.patch.object(daily.state, "folder", return_value=folder):
            self.assertTrue(daily.due(datetime(2027, 1, 1, tzinfo=timezone.utc)))
            self.assertIsNone(
                daily.wait_until(datetime(2027, 1, 1, tzinfo=timezone.utc)))

    def test_inbox_corrupt_stamps(self):
        folder = self.folder_with(
            {"replies_check": {"at": "junk", "recorded": "many"}})
        with mock.patch.object(inbox.state, "folder", return_value=folder), \
                mock.patch.object(inbox.mail, "mailapp_available",
                                  return_value=False):
            status = inbox.status()
            self.assertIsNone(status["checked_at"])
            self.assertEqual(0, status["recorded"])
            self.assertTrue(inbox.due(datetime(2027, 1, 1, tzinfo=timezone.utc)))


class FormatTests(unittest.TestCase):
    def test_format_salary_rejects_non_salaries(self):
        for value in (math.nan, math.inf, True, 0.4, 0, -5):
            self.assertIsNone(values.format_salary(value), repr(value))
        self.assertEqual("£40,000", values.format_salary(40000, currency="GBP"))

    def test_format_date_year_padded(self):
        self.assertEqual("01/02/0999", values.format_date(
            "0999-02-01", label="Start date (dd/mm/yyyy)"))

    def test_total_years_invalid_month_skipped(self):
        profile = {"evidence": {
            "bad": {"type": "role", "start": "2020-13", "end": "2025-01"},
            "bad2": {"type": "role", "start": "2020-00", "end": "2025-01"},
            "good": {"type": "role", "start": "2020-01", "end": "2022-12"}}}
        self.assertEqual(3, screening.total_years(profile))
        self.assertEqual(0, screening.total_years(None))


if __name__ == "__main__":
    unittest.main()
