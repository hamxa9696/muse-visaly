import tempfile
import unittest
from pathlib import Path

from ja.web import vault
from ja.writer import feedback


class FeedbackGuidance(unittest.TestCase):
    def test_notes_become_plain_lines_and_repeat_once(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(feedback.guidance(root), "")
            for _ in range(2):
                feedback.save(root, {"app_id": "A", "part": "letter", "verdict": "bad",
                                     "company": "Acme", "note": "Too formal; lead with the $2M."})
            feedback.save(root, {"app_id": "A", "part": "answers", "question": "Q", "note": ""})
            text = feedback.guidance(root)
            self.assertIn("FEEDBACK", text)
            self.assertEqual(text.count("Too formal"), 1)
            self.assertIn("disliked", text)
            self.assertEqual(set(feedback.latest(root, "A")), {"letter", "answers:Q"})

    def test_guidance_is_capped(self):
        with tempfile.TemporaryDirectory() as root:
            for n in range(40):
                feedback.save(root, {"app_id": "A", "part": "cv", "verdict": "bad",
                                     "note": f"note {n} " + "x" * 200})
            self.assertLessEqual(len(feedback.guidance(root)), feedback.LIMIT + 300)


class DocumentKinds(unittest.TestCase):
    def test_kinds_from_name_then_text(self):
        self.assertEqual(vault._kind("Morgan_Telnyx_BDR_CV.pdf", ""), "cv")
        self.assertEqual(vault._kind("Coursera 26SDJ.pdf", ""), "certificate")
        self.assertEqual(vault._kind("scan.pdf", "This certifies that Alex"), "certificate")
        self.assertEqual(vault._kind("note.pdf", "Dear Hiring Manager, ..."), "letter")
        self.assertEqual(vault._kind("candidate-interview-notes", ""), "notes")
        self.assertEqual(vault._kind("misc.pdf", "hello"), "other")


if __name__ == "__main__":
    unittest.main()
