"""Bit 62: content-first document sorting + profile salvage.

Live failure: a folder given against the CV slot held several CVs and
cover letters; sorting trusted the slot/name, and the writer draft
then failed all-or-nothing ("could not be checked against your
documents, so nothing was saved")."""

import base64
import json
import tempfile
import unittest
from pathlib import Path

from ja import docclass, onboard
from ja.inputs import compile_profile
from ja.web import state, vault

CV = """Alex Rivera
alex@example.com | London
Professional Summary
Programme manager with delivery experience.
Work Experience
Senior Programme Manager, Acme Ltd, London
2021 - Present
- Cut reporting time by 24% by automating the weekly report
- Led a team of 6 across three countries
Project Manager, Northwind Ltd, Manchester
2018 - 2021
- Delivered a migration for 400 users
Education
BSc Computer Science
Core Skills
Delivery, stakeholder management
"""
CV_OLD = CV.replace("2021 - Present", "2019 - 2021").replace(
    "Senior Programme Manager", "Programme Manager")
LETTER = """Dear Hiring Manager,
I am writing to apply for the Programme Manager role. My experience
leading delivery teams makes me a strong fit, and I would welcome the
opportunity to discuss it.
Yours sincerely,
Alex Rivera
"""
CERT = """Certificate of Completion
This is to certify that Alex Rivera has successfully completed the
Advanced Programme Management course. Credential ID ABC-123.
"""


class ClassifyTests(unittest.TestCase):
    def test_content_outranks_name_and_slot(self):
        self.assertEqual(
            docclass.classify("cv-final.pdf", LETTER, "CV")["kind"], "letter")
        self.assertEqual(
            docclass.classify("document1.pdf", CV, "Certificates")["kind"], "cv")
        self.assertEqual(
            docclass.classify("cv.pdf", CERT, "CV")["kind"], "certificate")
        self.assertEqual(
            docclass.classify("letter.pdf", CV, "Cover letters")["kind"], "cv")

    def test_unreadable_is_other_low_confidence(self):
        found = docclass.classify("scan.pdf", "")
        self.assertEqual(found["kind"], "other")
        self.assertLess(found["confidence"], 0.5)


class VaultSortingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self._real_folder = state.folder
        state.folder = lambda: self.folder

    def tearDown(self):
        state.folder = self._real_folder
        self.tmp.cleanup()

    def upload(self, name, text, folder="CV"):
        return vault.upload(name, base64.b64encode(text.encode()).decode(), folder)

    def test_mixed_folder_sorted_with_proof(self):
        self.upload("my-cv.txt", CV)
        letter = self.upload("cv-2.txt", LETTER)
        cert = self.upload("cv-3.txt", CERT)
        self.assertEqual(letter["kind"], "letter")
        self.assertEqual(cert["kind"], "certificate")
        docs = vault.documents()
        kinds = {d["name"]: d["kind"] for d in docs["documents"]}
        self.assertEqual(kinds, {"my-cv.txt": "cv", "cv-2.txt": "letter",
                                 "cv-3.txt": "certificate"})
        self.assertEqual(docs["counts"], {"cv": 1, "letter": 1, "certificate": 1})
        row = next(d for d in docs["documents"] if d["name"] == "cv-2.txt")
        self.assertTrue(row["reasons"])

    def test_multiple_cvs_primary_duplicate_and_override(self):
        self.upload("cv-2021.txt", CV_OLD)
        self.upload("cv-current.txt", CV)
        self.upload("cv-copy.txt", CV)
        docs = vault.documents()
        self.assertEqual(docs["primary_cv"], "cv-current.txt")
        dup = next(d for d in docs["documents"] if d["name"] == "cv-copy.txt")
        self.assertEqual(dup["duplicate_of"], "cv-current.txt")
        # candidate override wins over content and sticks
        vault.set_kind("cv-2021.txt", "other")
        docs = vault.documents()
        row = next(d for d in docs["documents"] if d["name"] == "cv-2021.txt")
        self.assertEqual(row["kind"], "other")
        self.assertTrue(row["override"])
        # candidate picks the main CV
        vault.set_kind("cv-copy.txt", primary=True)
        self.assertEqual(vault.documents()["primary_cv"], "cv-copy.txt")


def draft_with(**overrides):
    draft = {
        "name": "Alex Rivera", "contact": ["London", "alex@example.com"],
        "city": "London",
        "evidence": [
            {"id": "EV-ROLE-001", "type": "role",
             "title": "Senior Programme Manager", "company": "Acme Ltd",
             "city": "London", "start": "2021-01", "end": None,
             "description": "Senior Programme Manager at Acme Ltd in London.",
             "source": "letter.txt",  # wrong file: span lives in the CV
             "source_span": "Senior Programme Manager, Acme Ltd, London"},
            {"id": "EV-ACH-001", "type": "achievement",
             "parent_id": "EV-ROLE-001",
             "description": "Cut reporting time by 24% by automating the weekly report",
             "bullet": "Cut reporting time by 99% through automation",
             "skills": ["Delivery"], "source": "cv.txt",
             "source_span": "Cut reporting time by 24%"},
            {"id": "EV-BAD-001", "type": "tool", "title": "Excel",
             "description": "Excel", "source": "missing.pdf",
             "source_span": "Excel"},
        ],
        "positionings": [{"id": "POS-1", "titles": ["Programme Manager"],
                          "summaries": [{"id": "SUM-1",
                                         "text": "Programme Manager at Acme Ltd.",
                                         "evidence_ids": ["EV-ROLE-001"]}]}],
        "synonyms": {"not-a-skill": ["alias"]},
    }
    draft.update(overrides)
    return draft


class SalvageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        sources = onboard.workspace(self.folder)
        (sources / "cv.txt").write_text(CV, "utf-8")
        (sources / "letter.txt").write_text(LETTER, "utf-8")
        (sources.parent / "cv.txt.txt").write_text(CV, "utf-8")
        (sources.parent / "letter.txt.txt").write_text(LETTER, "utf-8")
        self.answers = {"name": "Alex Rivera", "email": "alex@example.com",
                        "city": "London"}

    def tearDown(self):
        self.tmp.cleanup()

    def test_wrong_source_bad_item_and_synonym_do_not_sink_profile(self):
        repaired = onboard.repair_draft(draft_with(), self.folder, self.answers)
        salvaged = onboard.salvage_draft(repaired, self.folder, self.answers)
        profile, _ = compile_profile(
            salvaged, onboard.workspace(self.folder).resolve())
        self.assertIn("EV-ROLE-001", profile["evidence"])
        self.assertIn("EV-ACH-001", profile["evidence"])
        self.assertNotIn("EV-BAD-001", profile["evidence"])
        # source remapped to the document containing the span
        self.assertEqual(
            profile["evidence"]["EV-ROLE-001"]["source"], "cv.txt")
        # invented number removed: bullet falls back to the evidence
        self.assertIn("24%", profile["evidence"]["EV-ACH-001"]["bullet"])
        self.assertNotIn("99%", profile["evidence"]["EV-ACH-001"]["bullet"])

    def test_compile_payload_orders_primary_cv_first_and_maps_kinds(self):
        sources = onboard.workspace(self.folder)
        (sources / onboard.ANSWERS_FILE).write_text(json.dumps({
            "name": "Alex Rivera", "email": "alex@example.com",
            "city": "London", "languages": {"en": "C1"},
            "target_countries": ["GB"], "role_families": ["project_delivery"]}),
            "utf-8")
        (sources.parent / "primary-cv.json").write_text(
            json.dumps({"name": "cv.txt"}), "utf-8")
        payload = onboard.compile_payload(self.folder)
        names = list(payload["sources"])
        self.assertEqual(names[0], "cv.txt")
        kinds = {d["name"]: d["kind"] for d in payload["documents"]}
        self.assertEqual(kinds["letter.txt"], "letter")
        self.assertEqual(kinds["cv.txt"], "cv")


if __name__ == "__main__":
    unittest.main()


class WriterProgressTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        sources = onboard.workspace(self.folder)
        (sources / "cv.txt").write_text(CV, "utf-8")
        (sources.parent / "cv.txt.txt").write_text(CV, "utf-8")
        (sources / onboard.ANSWERS_FILE).write_text(json.dumps({
            "name": "Alex Rivera", "email": "alex@example.com",
            "city": "London", "languages": {"en": "C1"},
            "target_countries": ["GB"],
            "role_families": ["project_delivery"]}), "utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_slow_writer_reports_stages_and_succeeds(self):
        import time as _time
        stages = []

        def slow(host, tier, prompt, config=None):
            _time.sleep(0.05)
            return json.dumps(draft_with(evidence=[
                e for e in draft_with()["evidence"]
                if e["id"] != "EV-BAD-001"], synonyms={}))

        staged = onboard.compile_and_stage(
            self.folder, host="codex", invoker=slow,
            progress=lambda stage, **d: stages.append(stage))
        self.assertTrue(staged["digest"])
        self.assertIn("reading-documents", stages)
        self.assertIn("waiting-writer", stages)
        self.assertIn("checking", stages)

    def test_cancel_and_timeout_and_malformed_are_plain(self):
        with self.assertRaises(ValueError) as caught:
            onboard.compile_and_stage(
                self.folder, host="codex",
                invoker=lambda *a, **k: "{}",
                cancelled=lambda: True)
        self.assertIn("cancelled", str(caught.exception))
        from ja import hosts
        self.assertIn("did not finish in time",
                      onboard.plain_profile_error(
                          hosts.HostTimeout("codex timed out.")))
        self.assertEqual(
            hosts.parse_json('{"a": 1,}'), {"a": 1})
        self.assertIn("shape Visaly could not read",
                      onboard.plain_profile_error(
                          ValueError("The model did not return a JSON object.")))
