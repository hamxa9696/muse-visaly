"""Non-web forms (Muse Visaly Bit 14): PDF AcroForm, DOCX, email draft.

Fixtures are generated in code with fictional data only. Every field is
dispositioned in the ledger; filled means read back from the written
copy; sensitive/legal/signature fields park; originals are untouched;
nothing is sent.
"""

import json
import tempfile
import unittest
from pathlib import Path

from ja import docforms, screening

try:
    import docx  # noqa: F401
    import pypdf

    HAVE_DEPS = True
except ImportError:
    HAVE_DEPS = False


def make_facts(folder):
    sources = folder / "onboarding" / "sources"
    sources.mkdir(parents=True)
    (sources / "onboarding-answers.json").write_text(json.dumps({
        "email": "alex@example.com", "phone": "+44 7700 900123",
        "notice_period": "1 month", "earliest_start": "2027-02-01",
        "salary_floor": {"GBP": 40000},
        "needs_sponsorship": {"default": False},
    }), "utf-8")
    profile = {"name": "Alex Rivera", "city": "Bristol, United Kingdom",
               "contact": ["Bristol, UK", "+44 7700 900123",
                           "alex@example.com"], "evidence": {}}
    job = {"company": "Northwind Ltd", "title": "Project Manager",
           "country": "GB"}
    return screening.Facts(folder, profile, job, "Dear Hiring Manager, ...")


def make_pdf(path, fields):
    """A minimal AcroForm PDF. fields: (name, label, ft, flags, extra)."""
    from pypdf import PdfWriter
    from pypdf.generic import (
        ArrayObject,
        DictionaryObject,
        NameObject,
        NumberObject,
        TextStringObject,
    )

    writer = PdfWriter()
    page = writer.add_blank_page(612, 792)
    annots, roots = ArrayObject(), ArrayObject()
    for index, (name, label, ft, flags, extra) in enumerate(fields):
        if ft == "/Radio":  # parent field, one widget kid per choice
            parent = DictionaryObject()
            parent.update({
                NameObject("/FT"): NameObject("/Btn"),
                NameObject("/T"): TextStringObject(name),
                NameObject("/TU"): TextStringObject(label),
                NameObject("/Ff"): NumberObject(flags | (1 << 15)),
            })
            kids = ArrayObject()
            for offset, state in enumerate(extra):
                kid = DictionaryObject()
                kid.update({
                    NameObject("/Type"): NameObject("/Annot"),
                    NameObject("/Subtype"): NameObject("/Widget"),
                    NameObject("/F"): NumberObject(4),
                    NameObject("/Rect"): ArrayObject(
                        NumberObject(v) for v in
                        (72 + offset * 40, 700 - index * 40,
                         92 + offset * 40, 720 - index * 40)),
                })
                kid.update(appearance([state, "Off"]))
                ref = writer._add_object(kid)
                kid[NameObject("/P")] = page.indirect_reference
                kids.append(ref)
                annots.append(ref)
            parent[NameObject("/Kids")] = kids
            pref = writer._add_object(parent)
            for kid in kids:
                kid.get_object()[NameObject("/Parent")] = pref
            roots.append(pref)
            continue
        field = DictionaryObject()
        field.update({
            NameObject("/Type"): NameObject("/Annot"),
            NameObject("/Subtype"): NameObject("/Widget"),
            NameObject("/FT"): NameObject(ft),
            NameObject("/T"): TextStringObject(name),
            NameObject("/TU"): TextStringObject(label),
            NameObject("/Ff"): NumberObject(flags),
            NameObject("/F"): NumberObject(4),
            NameObject("/Rect"): ArrayObject(
                NumberObject(v) for v in (72, 700 - index * 40, 372,
                                          720 - index * 40)),
            NameObject("/DA"): TextStringObject("/Helv 10 Tf 0 g"),
        })
        field.update(extra)
        ref = writer._add_object(field)
        field[NameObject("/P")] = page.indirect_reference
        annots.append(ref)
        roots.append(ref)
    page[NameObject("/Annots")] = annots
    acro = DictionaryObject()
    acro.update({NameObject("/Fields"): roots,
                 NameObject("/NeedAppearances"): pypdf.generic.BooleanObject(True)})
    writer._root_object[NameObject("/AcroForm")] = writer._add_object(acro)
    with path.open("wb") as handle:
        writer.write(handle)


def appearance(states):
    from pypdf.generic import DictionaryObject, NameObject

    normal = DictionaryObject()
    for state in states:
        normal[NameObject("/" + state)] = DictionaryObject()
    ap = DictionaryObject()
    ap[NameObject("/N")] = normal
    return {NameObject("/AP"): ap, NameObject("/AS"): NameObject("/Off")}


@unittest.skipUnless(HAVE_DEPS, "render dependencies (pypdf/docx) not installed")
class PdfFormTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="visaly-docforms-")
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.facts = make_facts(self.folder)

    def test_pdf_fills_reads_back_and_parks_the_candidates_own(self):
        from pypdf.generic import ArrayObject, NameObject, TextStringObject

        source = self.folder / "application.pdf"
        make_pdf(source, [
            ("full_name", "Full name", "/Tx", 2, {}),
            ("email", "Email", "/Tx", 2, {}),
            ("email_again", "Email", "/Tx", 0, {}),  # duplicate label
            ("notice", "Notice period", "/Tx", 0, {}),
            ("start", "Earliest start date", "/Tx", 0, {}),
            ("salary", "Salary expectations", "/Tx", 0, {}),
            ("travel", "Willing to travel", "/Btn", 0, appearance(["Yes", "Off"])),
            ("sponsor", "Will you require visa sponsorship?", "/Radio", 2,
             ["Yes", "No"]),
            ("country", "Country of residence", "/Ch", 2, {
                NameObject("/Opt"): ArrayObject(
                    TextStringObject(o) for o in
                    ("Ireland", "United Kingdom", "Canada"))}),
            ("skills", "Skills", "/Ch", 1 << 21, {
                NameObject("/Opt"): ArrayObject(
                    TextStringObject(o) for o in ("Python", "SQL", "Go"))}),
            ("gender", "Gender", "/Ch", 2, {
                NameObject("/Opt"): ArrayObject(
                    TextStringObject(o) for o in
                    ("Male", "Female", "Prefer not to say"))}),
            ("declare", "I confirm the declaration is true", "/Btn", 2,
             appearance(["Yes", "Off"])),
            ("sig", "Signature", "/Sig", 2, {}),
            ("postcode", "Postcode", "/Tx", (1 << 24), {
                NameObject("/MaxLen"): pypdf.generic.NumberObject(8)}),
        ])
        before = source.read_bytes()
        result = docforms.fill_pdf(source, self.facts,
                                   out_dir=self.folder / "out", host=None)
        self.assertEqual(before, source.read_bytes())  # original untouched
        self.assertFalse(result["sent"])
        ledger = result["ledger"]
        by_label = {}
        for entry in ledger["fields"]:
            by_label.setdefault(entry["label"], []).append(entry)
        for label in ("Full name", "Email", "Notice period",
                      "Country of residence"):
            self.assertTrue(all(e["disposition"] == "filled"
                                for e in by_label[label]), (label, by_label))
        self.assertEqual(2, len(by_label["Email"]))  # duplicates accounted
        for label in ("Gender", "I confirm the declaration is true",
                      "Signature"):
            self.assertEqual("parked", by_label[label][0]["disposition"], label)
            self.assertTrue(by_label[label][0]["reason"])
        # required parked (gender/declaration/signature) blocks filled
        self.assertFalse(ledger["filled_ok"])
        self.assertTrue(ledger["complete"])
        # read back the written copy independently
        from pypdf import PdfReader

        values = {name: field.get("/V")
                  for name, field in PdfReader(result["output"])
                  .get_fields().items()}
        self.assertEqual("Alex Rivera", values["full_name"])
        self.assertEqual("alex@example.com", values["email_again"])
        self.assertIn("2027", str(values["start"]))
        self.assertIn("40,000", str(values["salary"]))
        self.assertIn(str(values["travel"]), ("/Yes", "Yes", None)[:2]
                      if values["travel"] else (None,))
        self.assertEqual("/No", str(values["sponsor"]))  # radio group read back
        self.assertFalse(values["gender"])  # never filled
        self.assertFalse(values["sig"])

    def test_encrypted_and_scanned_pdfs_park_plainly(self):
        from pypdf import PdfWriter

        encrypted = self.folder / "locked.pdf"
        writer = PdfWriter()
        writer.add_blank_page(200, 200)
        writer.encrypt("secret")
        with encrypted.open("wb") as handle:
            writer.write(handle)
        seen = docforms.inspect_pdf(encrypted)
        self.assertIn("password-protected", seen["parked_document"])

        scanned = self.folder / "scan.pdf"
        writer = PdfWriter()
        writer.add_blank_page(200, 200)
        with scanned.open("wb") as handle:
            writer.write(handle)
        seen = docforms.inspect_pdf(scanned)
        self.assertIn("scanned", seen["parked_document"])
        result = docforms.fill_pdf(scanned, self.facts,
                                   out_dir=self.folder / "out", host=None)
        self.assertEqual("", result["output"])
        self.assertFalse(result["sent"])


@unittest.skipUnless(HAVE_DEPS, "render dependencies (pypdf/docx) not installed")
class DocxFormTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="visaly-docforms-")
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.facts = make_facts(self.folder)

    def test_docx_table_placeholders_and_controls(self):
        from docx import Document
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn

        source = self.folder / "form.docx"
        document = Document()
        document.add_paragraph("Application for {{Full name}}")
        document.add_paragraph("Contact: [Email]")
        table = document.add_table(rows=3, cols=2)
        table.rows[0].cells[0].text = "Notice period"
        table.rows[0].cells[1].text = ""
        table.rows[1].cells[0].text = "Gender"
        table.rows[1].cells[1].text = "____"
        table.rows[2].cells[0].text = "Signature"
        table.rows[2].cells[1].text = ""
        paragraph = document.add_paragraph()
        sdt = OxmlElement("w:sdt")
        props = OxmlElement("w:sdtPr")
        alias = OxmlElement("w:alias")
        alias.set(qn("w:val"), "Phone number")
        props.append(alias)
        content = OxmlElement("w:sdtContent")
        run = OxmlElement("w:r")
        text = OxmlElement("w:t")
        text.text = "Click here to enter text"
        run.append(text)
        content.append(run)
        sdt.append(props)
        sdt.append(content)
        paragraph._p.append(sdt)
        document.save(str(source))
        before = source.read_bytes()

        result = docforms.fill_docx(source, self.facts,
                                    out_dir=self.folder / "out", host=None)
        self.assertEqual(before, source.read_bytes())
        self.assertFalse(result["sent"])
        by_label = {e["label"]: e for e in result["ledger"]["fields"]}
        for label in ("Full name", "Email", "Notice period", "Phone number"):
            self.assertEqual("filled", by_label[label]["disposition"],
                             (label, by_label))
        for label in ("Gender", "Signature"):
            self.assertEqual("parked", by_label[label]["disposition"], label)
        self.assertFalse(result["ledger"]["filled_ok"])
        back = Document(result["output"])
        text = "\n".join([p.text for p in back.paragraphs]
                         + [c.text for t in back.tables
                            for r in t.rows for c in r.cells]
                         + [n.text or "" for n in
                            back.element.body.iter(qn("w:t"))])
        self.assertIn("Alex Rivera", text)
        self.assertIn("alex@example.com", text)
        self.assertIn("1 month", text)
        self.assertNotIn("{{Full name}}", text)


class EmailDraftTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="visaly-docforms-")
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.facts = make_facts(self.folder)

    def test_questions_parsed_and_draft_never_sent(self):
        questions = docforms.parse_email_questions(
            "To apply, email us your CV.\n"
            "Please answer:\n"
            "1. What is your notice period?\n"
            "2. Will you require visa sponsorship?\n"
            "- What is your gender?\n"
            "What is your notice period?\n")
        self.assertEqual(3, len(questions))
        cv = self.folder / "Alex Rivera CV.pdf"
        cv.write_bytes(b"%PDF-1.4 fictional")
        result = docforms.email_draft(
            self.facts, to="jobs@northwind.example",
            subject="Application: Project Manager",
            questions_text="\n".join(
                f"{i}. {q}" for i, q in enumerate(questions, 1)),
            body="Dear Hiring Manager,\n\nI would like to apply.",
            attachments=[cv], out_dir=self.folder / "out", host=None)
        self.assertFalse(result["sent"])
        self.assertEqual(["Alex Rivera CV.pdf"], result["attachments"])
        draft = Path(result["output"]).read_bytes().decode("utf-8", "replace")
        self.assertIn("X-Visaly-Draft", draft)
        self.assertIn("1 month", draft)
        self.assertIn("[Left for you", draft)  # gender parked, not answered
        by_label = {e["label"]: e for e in result["ledger"]["fields"]}
        self.assertEqual("parked",
                         by_label["What is your gender?"]["disposition"])
        self.assertFalse(result["ledger"]["filled_ok"])


if __name__ == "__main__":
    unittest.main()
