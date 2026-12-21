"""The form zoo (Muse Visaly Bit 3): proof per control kit and ATS shape.

Fixture pages in tests/zoo/ reproduce each kit's real behaviour in vanilla
JS (no CDN, no vendored framework — the driver is what is under test), and
each ATS shape structurally, with fictional data only. The manifest is the
index: every fixture names its expected controls and parked dispositions.

Gate, per fixture, in a real browser (JA_TEST_RENDER=1, as the bench):
the Bit 2 ledger inventory finds 100% of the expected controls, the worker
fills each one (read back from the page's own state) or parks it with a
reason, and a required parked control blocks the filled verdict.
Static manifest tests run everywhere, browser or not.
"""

import base64
import importlib.util
import json
import os
import re
import time
import unittest
from collections import Counter
from pathlib import Path

import test_filler

from ja import forms, ledger
from ja.web import handoff

ZOO = Path(__file__).parent / "zoo"
ROOT = Path(__file__).resolve().parents[1]
# Framework v5 universal sentinels (bit84): every zoo fixture page
# is sentinel-checked after the fill. Fixtures model employer
# forms, so their own layout/duplicates/unnamed controls are
# recorded in stats but not asserted; raw machine words and
# console errors are Visaly's to own on any page it touches.
_spec = importlib.util.spec_from_file_location(
    "visaly_sentinels", ROOT / "scripts" / "sentinels.py")
sentinels = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sentinels)
MANIFEST = json.loads((ZOO / "manifest.json").read_text("utf-8"))
FIXTURES = MANIFEST["fixtures"]
SHARED = ((Path(__file__).parent / "bench" / "bench.js").read_text("utf-8") + "\n" +
          (ZOO / "zoo.js").read_text("utf-8"))

REQUIRED_KITS = {"Native HTML", "React Select", "MUI", "Ant Design",
                 "Radix / Headless UI", "Chakra / PrimeReact", "Select2 / Chosen"}
REQUIRED_ATS = {"Greenhouse", "Lever", "Ashby", "Workday (multi-step)",
                "SmartRecruiters", "iCIMS", "Taleo", "SuccessFactors",
                "Workable", "BambooHR"}


def page_of(fixture):
    html = (ZOO / fixture["file"]).read_text("utf-8")
    # data: icon stops the browser asking /favicon.ico, whose 404
    # console error is the fixture server's, not Visaly's (bit84
    # Windows CI: ats-ashby sentinel false positive).
    return (f'<link rel="icon" href="data:,">'
            f"<script>{SHARED}</script>\n" + html)


def expected(fixture):
    html = (ZOO / fixture["file"]).read_text("utf-8")
    found = re.search(r'<script id="expect" type="application/json">(.*?)</script>',
                      html, re.S)
    return json.loads(found.group(1))


def fold(text):
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def same(want, got):
    squash = lambda s: re.sub(r"[\s]+", "", str(s).lower())  # noqa: E731
    return squash(want) == squash(got) or (
        bool(squash(want)) and squash(want) in squash(got) and
        (len(want) > 3 or squash(got).endswith(".pdf")))


class ZooManifestTests(unittest.TestCase):
    """The zoo stays complete and self-contained, browser or not."""

    def test_every_required_kit_and_ats_has_a_fixture(self):
        names = {f["name"] for f in FIXTURES}
        self.assertLessEqual(REQUIRED_KITS, names)
        self.assertLessEqual(REQUIRED_ATS, names)

    def test_manifest_and_files_agree_and_nothing_is_fetched(self):
        on_disk = {f"fixtures/{p.name}" for p in (ZOO / "fixtures").glob("*.html")}
        listed = {f["file"] for f in FIXTURES}
        self.assertEqual(on_disk, listed)
        self.assertEqual(len(FIXTURES), len({f["id"] for f in FIXTURES}))
        for fixture in FIXTURES:
            html = (ZOO / fixture["file"]).read_text("utf-8")
            with self.subTest(fixture=fixture["id"]):
                # self-contained: no CDN, no external script/style/frame
                self.assertNotRegex(html, r'<(?:script|link|iframe|img)[^>]+(?:src|href)="https?://')
                want = expected(fixture)
                self.assertLessEqual(set(want["read"]) | set(want.get("parked") or {}),
                                     set(fixture["controls"]))
                self.assertGreaterEqual(len(fixture["controls"]), 3)

    def test_zoo_covers_a_meaningful_number_of_controls(self):
        controls = sum(len(f["controls"]) for f in FIXTURES)
        self.assertGreaterEqual(len(FIXTURES), 20)
        self.assertGreaterEqual(controls, 110)


for fixture in FIXTURES:
    test_filler.PAGES["zoo-" + fixture["id"]] = page_of(fixture)

SHARED_PARTS = ("setUpClass", "start", "tearDownClass", "resolver", "launch", "fill",
                "page", "setUp", "later", "busy", "fields", "advisor", "matcher")


@unittest.skipUnless(os.environ.get("JA_TEST_RENDER"), "Set JA_TEST_RENDER for browser tests")
class ZooTests(unittest.TestCase):
    scores = {}
    timings = {}

    def ledger_entries(self, page, filled_labels):
        got = page.evaluate(forms.LEDGER_JS,
                            {"filled": filled_labels, "reasons": {}})
        return ledger.reconcile(got.get("inventories") or {},
                                {label: "filled" for label in filled_labels})

    def run_fixture(self, fixture):
        started = time.time()
        want = expected(fixture)
        app = "APP-zoo" + fixture["id"]
        answers = dict(want["answers"])
        answers.update(fixture.get("candidate_answers") or {})
        self.forms[app] = {
            "app": app, "company": "Northwind",
            "url": f"{self.base}/zoo-{fixture['id']}/x", "site": "127.0.0.1",
            "start": ["Apply now"], "patience": 25,
            "answers": {k: v for k, v in answers.items() if v is not None},
            "files": [{"kind": kind, "name": f"Alex Rivera {title}.pdf",
                       "type": "application/pdf",
                       "b64": base64.b64encode(b"%PDF-1.4 zoo").decode()}
                      for kind, title in (("cv", "CV"), ("letter", "Cover letter"))]}
        errors = []
        listen = lambda m: m.type == "error" and errors.append(m.text)  # noqa: E731
        self.context.on("console", listen)
        self.context.on("weberror", lambda e: errors.append(str(e.error)))
        result = {}
        try:
            result = handoff.open_filled(app)
        except ValueError:
            pass  # a required parked control (signature) still says what it took
        page = self.page(f"/zoo-{fixture['id']}/")
        read_labels = list(want["read"])
        filled_labels = [label for label in read_labels
                         if want["answers"].get(label) is not None or label in answers]
        ledgers = [self.ledger_entries(page, filled_labels)]
        if fixture.get("candidate_click"):
            # the candidate moves the form on (Next / Add another): the helper's
            # later rounds must account for and fill what appears
            page.get_by_role("button", name=fixture["candidate_click"],
                             exact=True).first.click()
            page.wait_for_timeout(2500)
            ledgers.append(self.ledger_entries(page, filled_labels))
        # poll the page's own state until it holds everything (async lists,
        # parse-prefill overwrites and later rounds settle), bounded
        deadline = time.time() + 6
        got = {}
        while time.time() < deadline:
            got = page.evaluate("benchRead()")
            if all(same(read, got.get(label, "")) for label, read in want["read"].items()):
                break
            page.wait_for_timeout(250)
        if os.environ.get("ZOO_DEBUG"):
            note = page.evaluate(
                "(document.getElementById('visaly-note') || {}).innerText || ''")
            print("LEDGER", [(e["label"], e["disposition"]) for led in ledgers
                             for e in led["entries"]])
            print(f"\nDEBUG {fixture['id']} got={got} "
                  f"asked={self.asked} note={note!r} errors={errors}")
        held = 0
        for label, read in want["read"].items():
            ok = same(read, got.get(label, ""))
            held += ok
            with self.subTest(control=f"{fixture['id']}: {label}"):
                self.assertTrue(ok, f"wanted {read!r}, the page took "
                                    f"{got.get(label)!r}; errors: {errors[:3]}")
        # inventory: every expected control found, duplicates counted
        found = Counter()
        dispositions = {}
        for led in ledgers:
            for entry in led["entries"]:
                if entry["question"]:
                    found[fold(entry["label"])] += 1
                    dispositions.setdefault(fold(entry["label"]), set()).add(
                        entry["disposition"])
        for label, count in Counter(fold(c) for c in fixture["controls"]).items():
            with self.subTest(inventory=f"{fixture['id']}: {label}"):
                self.assertGreaterEqual(
                    found[label], count,
                    f"ledger found {found[label]} of {count} {label!r}; "
                    f"entries: {sorted(found)}")
        for label in fixture.get("after_controls") or []:
            with self.subTest(inventory=f"{fixture['id']} after: {label}"):
                self.assertGreaterEqual(found[fold(label)], 1)
        # parked controls: dispositioned parked/uninspectable with a reason,
        # and a required one blocks the filled verdict
        parked = want.get("parked") or {}
        for label in parked:
            with self.subTest(parked=f"{fixture['id']}: {label}"):
                self.assertTrue(
                    dispositions.get(fold(label), set()) &
                    {"parked", "uninspectable"},
                    f"{label!r} dispositions: {dispositions.get(fold(label))}")
        if parked:
            summary = (result.get("ledger") or {})
            self.assertFalse(summary.get("filled_ok", True),
                             f"required parked must block filled: {summary}")
            self.assertTrue(summary.get("required_unaccounted"),
                            f"required parked must be named: {summary}")
        self.assertNotEqual("SENT", page.title())  # it never presses Submit
        findings = sentinels.check_page(
            page, f"zoo-{fixture['id']}", errors,
            classes=("raw-text", "console-network"))
        with self.subTest(sentinels=fixture["id"]):
            self.assertEqual(
                [], [f"{f['sentinel']}: {f['detail']}"
                     for f in findings],
                f"sentinel findings on zoo fixture {fixture['id']!r}")
        self.scores[fixture["id"]] = (held, len(want["read"]))
        self.timings[fixture["id"]] = round(time.time() - started, 1)

    @classmethod
    def tearDownClass(cls):
        print("\nForm zoo (held / controls, seconds):")
        for fid, (held, count) in cls.scores.items():
            print(f"  {fid:24} {held}/{count}  {cls.timings.get(fid)}s")
        if cls.timings:
            print(f"  total {sum(cls.timings.values()):.1f}s for "
                  f"{len(cls.timings)} fixtures")
        test_filler.HelperInABrowserTests.__dict__["tearDownClass"].__func__(cls)


for part in SHARED_PARTS:
    if part not in ZooTests.__dict__:
        setattr(ZooTests, part, test_filler.HelperInABrowserTests.__dict__[part])

only = os.environ.get("ZOO_ONLY")
for fixture in FIXTURES:
    if only and fixture["id"] not in only.split(","):
        continue
    setattr(ZooTests, "test_" + fixture["id"].replace("-", "_"),
            lambda self, fixture=fixture: self.run_fixture(fixture))

if __name__ == "__main__":
    unittest.main()
