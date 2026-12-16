"""Multi-step & conditional forms end-to-end (Muse Visaly Bit 7).

Pure readings (steps.py), the step graph kept with the fill session, and
the automatic walker against multi-step fixtures: conditional reveals,
dependent lists, validation routing, back-navigation, review sweeps,
add-another blocks, expiry between steps, and a long form. The helper's
half is proved by the zoo's flow-multistep fixture.
"""

import os
import tempfile
import unittest
from pathlib import Path

import test_forms

from ja import fillsession, steps
from ja.db import transaction


class ProgressAndNavTests(unittest.TestCase):
    def test_progress_readings(self):
        self.assertEqual({"current": 2, "total": 5, "percent": 40},
                         steps.parse_progress("Step 2 of 5 — Experience"))
        self.assertEqual(3, steps.parse_progress("Schritt 3 von 4")["current"])
        self.assertEqual(1, steps.parse_progress("Étape 1 sur 3")["current"])
        self.assertEqual({"percent": 60}, steps.parse_progress("60% complete"))
        self.assertEqual({}, steps.parse_progress("Apply for this job"))
        self.assertEqual({}, steps.parse_progress("Step 9 of 4"))  # lying: ignored

    def test_navigation_words_are_told_apart(self):
        self.assertEqual("next", steps.nav_kind("Save and Continue"))
        self.assertEqual("next", steps.nav_kind("Weiter"))
        self.assertEqual("back", steps.nav_kind("Previous step"))
        self.assertEqual("save_exit", steps.nav_kind("Save and finish later"))
        self.assertEqual("edit", steps.nav_kind("Edit"))
        self.assertEqual("submit", steps.nav_kind("Submit application"))
        self.assertEqual("submit", steps.nav_kind("Bewerbung absenden"))
        self.assertEqual("", steps.nav_kind("Add another employer"))

    def test_review_and_draft_recognition(self):
        self.assertTrue(steps.is_review("Review your application", []))
        self.assertFalse(steps.is_review("Review your application",
                                         [{"type": "text"}] * 6))
        self.assertTrue(steps.draft_saved("Your draft saved just now"))


class GraphTests(unittest.TestCase):
    def step(self, graph, labels, branches=None, dispositions=None, progress=None):
        return steps.record_step(
            graph, url="https://jobs.example/apply",
            fields=[{"label": label} for label in labels],
            branches=branches or {}, dispositions=dispositions or {},
            progress=progress or {})

    def test_branch_change_marks_later_steps_stale_until_reseen(self):
        graph = steps.new_graph()
        self.step(graph, ["Sponsorship"], branches={"Sponsorship": "No"})
        self.step(graph, ["Employer"])
        self.step(graph, ["Review"])
        self.assertEqual([], graph["stale"])
        self.step(graph, ["Sponsorship"], branches={"Sponsorship": "Yes"})
        self.assertEqual(2, len(graph["stale"]))
        self.assertFalse(steps.graph_verdict(graph)["filled_ok"])
        self.step(graph, ["Employer"])  # re-seen and re-accounted
        self.assertEqual(1, len(graph["stale"]))

    def test_summary_never_lies_about_the_total(self):
        graph = steps.new_graph()
        self.step(graph, ["Name"], progress={"current": 1, "total": 2})
        self.step(graph, ["Employer"], progress={"current": 2, "total": 2})
        self.step(graph, ["Review"], progress={"current": 2, "total": 2})
        self.assertIn("Step 3 of 3", steps.graph_summary(graph))

    def test_verdict_blocks_required_parked_and_review_mismatch(self):
        graph = steps.new_graph()
        self.step(graph, ["Email"], dispositions={"Email": "parked-required"})
        self.assertFalse(steps.graph_verdict(graph)["filled_ok"])
        graph = steps.new_graph()
        self.step(graph, ["Email"], dispositions={"Email": "filled"})
        graph["review"] = {"mismatched": ["Email"], "clean": False}
        verdict = steps.graph_verdict(graph)
        self.assertFalse(verdict["filled_ok"])
        self.assertIn("Email", verdict["reasons"][0])

    def test_no_answers_in_the_graph(self):
        graph = steps.new_graph()
        self.step(graph, ["Why us?"],
                  branches={"Why us?": "a long written answer with many words"})
        self.assertEqual({}, graph["steps"][0]["branches"])


class ConditionalTests(unittest.TestCase):
    def test_diff_revealed_hidden_required_and_dependent_options(self):
        before = [{"label": "Country", "options": ["UK"]},
                  {"label": "Sponsorship", "required": True},
                  {"label": "Old question"}]
        after = [{"label": "Country", "options": ["UK"]},
                 {"label": "State", "options": ["London"], "required": True},
                 {"label": "Sponsorship", "required": False}]
        diff = steps.diff_fields(before, after)
        self.assertEqual(["State"], diff["revealed"])
        self.assertEqual(["Old question"], diff["hidden"])
        self.assertEqual(["Sponsorship"], diff["no_longer_required"])

    def test_repeat_plan_adds_only_what_exists_and_never_removes(self):
        entries = [{"title": "Engineer", "company": "Northwind"},
                   {"title": "Engineer", "company": "Northwind"},  # duplicate
                   {"title": "Analyst", "company": "Contoso"}]
        plan = steps.repeat_plan(1, entries)
        self.assertEqual((1, 0), (plan["add"], plan["remove"]))
        self.assertEqual(2, len(plan["entries"]))
        plan = steps.repeat_plan(4, entries)  # extra blocks: candidate's to remove
        self.assertEqual((0, 2, 0), (plan["add"], plan["extra_blocks"], plan["remove"]))


class ValidationTests(unittest.TestCase):
    def test_safe_format_fixes_only(self):
        self.assertEqual("alex@example.com",
                         steps.fix_value("Email", " Alex@Example.COM "))
        self.assertEqual("40000", steps.fix_value("Salary", "£40,000"))
        self.assertEqual("01/02/2027",
                         steps.fix_value("Start date", "2027-02-01", "use DD/MM/YYYY"))
        self.assertEqual("https://linkedin.example/in/alex",
                         steps.fix_value("LinkedIn profile", "linkedin.example/in/alex"))
        self.assertEqual("+447700900123",
                         steps.fix_value("Phone", "+44 7700 900123", "digits only"))
        self.assertIsNone(steps.fix_value("Phone", "123", "valid phone"))
        self.assertIsNone(steps.fix_value("Why us?", "Because reasons", "too short"))

    def test_routing_this_step_earlier_step_unknown(self):
        routed = steps.route_validation(
            [{"label": "Phone", "message": "Enter a valid phone number"},
             {"label": "Email", "message": "Email is already registered"},
             {"label": "Mystery", "message": "Something is wrong"}],
            [{"label": "Phone"}], known_labels=["Email", "Phone"])
        self.assertEqual(["this-step", "earlier-step", "unknown"],
                         [r["where"] for r in routed])
        self.assertTrue(routed[0]["fixable"])

    def test_review_sweep_matches_shown_and_names_mismatch(self):
        check = steps.review_check(
            {"Email": "alex@example.com", "Phone": "07700 900123",
             "Start date": "01/02/2027", "Notice period": "3 months"},
            {"Email": "alex@example.com", "Phone": "+44 7700 900123",
             "Start date": "2027-02-01", "Notice period": "1 month",
             "Why us?": "not shown"})
        self.assertEqual(["Notice period"], check["mismatched"])
        self.assertEqual(["Why us?"], check["not_shown"])
        self.assertFalse(check["clean"])


class SessionGraphTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        with transaction(self.folder, create=True):
            pass
        fillsession.start(self.folder, "APP-steps", "https://jobs.example/apply")

    def test_graph_persists_and_merges_across_visits(self):
        fillsession.record_steps(self.folder, "APP-steps", {"steps": [
            {"fields": ["Full name"], "progress": {"current": 1, "total": 3},
             "dispositions": {"Full name": "filled"}}]})
        session = fillsession.record_steps(self.folder, "APP-steps", {"steps": [
            {"fields": ["Employer"], "progress": {"current": 2, "total": 3},
             "dispositions": {"Employer": "filled"}}]})
        self.assertEqual(2, len(session["steps"]["steps"]))
        self.assertIn("Step 2 of 3", session["step"])
        self.assertIn("Step 2 of 3",
                      fillsession.heartbeat(self.folder, "APP-steps")["progress"])

    def test_review_mismatch_blocks_done(self):
        session = fillsession.record_result(self.folder, "APP-steps", {
            "ok": True, "filled_labels": ["Email"], "left": [],
            "steps": {"steps": [{"fields": ["Email"],
                                 "dispositions": {"Email": "filled"}}],
                      "review": {"mismatched": ["Email"], "clean": False}}})
        self.assertEqual("parked", session["state"])
        self.assertIn("review page disagrees", session["reason"])


PAGES = {
    "/cond": """<p>Step 1 of 2</p><form method=post action="/cond2">
        <label>Full Name <input name=name required></label>
        <fieldset><legend>Require sponsorship?</legend>
          <label><input type=radio name=spon value=yes required
            onclick="document.getElementById('details').style.display='block'"> Yes</label>
          <label><input type=radio name=spon value=no> No</label></fieldset>
        <span id="details" style="display:none">
          <label>Sponsorship details <input name=details required></label></span>
        <button type=submit>Next</button></form>""",
    "/cond2": """<p>Step 2 of 2</p><form method=post action="/done">
        <label>Country <select name=country required
          onchange="var s=document.getElementById('state'); s.innerHTML='';
            ['Select…','London','Manchester'].forEach(function(n){
              var o=document.createElement('option'); o.textContent=n;
              if(n==='Select…') o.value=''; s.appendChild(o);});">
          <option value="">Select…</option><option>United Kingdom</option>
          <option>Ireland</option></select></label>
        <label>State <select name=state id="state" required>
          <option value="">Select…</option></select></label>
        <button type=submit>Submit</button></form>""",
    "/fix": """<form method=post action="/fix2" onsubmit="
          var v=document.querySelector('[name=salary]').value;
          if (!/^\\d+$/.test(v)) {
            document.getElementById('err').style.display='block'; return false; }">
        <label>Salary expectation <input name=salary required
          aria-describedby="err" aria-invalid="true"></label>
        <div id="err" role="alert" style="display:none">Enter a valid number, digits only</div>
        <button type=submit>Next</button></form>""",
    "/fix2": """<form method=post action="/done">
        <label>Email <input name=email type=email required></label>
        <button type=submit>Submit</button></form>""",
    "/review-bad": """<form method=post action="/review-bad2">
        <label>Email <input name=email type=email required></label>
        <button type=submit>Next</button></form>""",
    "/review-bad2": """<h2>Review your application</h2>
        <dl><dt>Email</dt><dd>someone-else@example.com</dd></dl>
        <form method=post action="/done"><button type=submit>Submit</button></form>""",
    "/review-next": """<form method=post action="/review-next2">
        <label>Email <input name=email type=email required></label>
        <button type=submit>Next</button></form>""",
    "/review-next2": """<h2>Review your application</h2>
        <dl><dt>Email</dt><dd>synthetic@example.com</dd></dl>
        <form method=post action="/done"><button type=submit>Continue</button></form>""",
    "/history": """<form method=post action="/done"><div id="blocks">
        <label>Job title <input name=title1 required></label>
        <label>Employer <input name=employer1 required></label></div>
        <button type=button onclick="
          var d=document.createElement('div');
          d.innerHTML='<label>Job title <input name=title2 required></label>' +
            '<label>Employer <input name=employer2 required></label>';
          document.getElementById('blocks').appendChild(d);">
          Add another employer</button>
        <button type=submit>Submit</button></form>""",
    "/expire1": """<p>Step 1 of 3</p><form method=post action="/expire2">
        <label>Full Name <input name=name required></label>
        <button type=submit>Next</button></form>""",
    "/expire2": """<h1>Sign In</h1><p>Your session has expired.</p>
        <form><label>Email <input type=email></label>
        <label>Password <input type=password></label>
        <button>Sign In</button></form>""",
    "/back1": """<form method=post action="/back2">
        <label>Email <input name=email type=email required></label>
        <button type=submit>Next</button></form>""",
    "/back2": """<form method=post action="/back2" onsubmit="
          if (!window.fixed) { window.fixed = true;
            document.getElementById('err').style.display='block'; return false; }">
        <label>Phone <input name=phone required></label>
        <div id="err" role="alert" style="display:none">
          <a href="#email-box">Email</a>: this email is already registered</div>
        <input id="email-box" type=hidden>
        <button type=button onclick="location.href='/back1'">Back</button>
        <button type=submit>Next</button></form>""",
}
for number in range(1, 9):  # a long form: eight steps, then review
    last = number == 8
    PAGES[f"/long{number}"] = f"""<p>Step {number} of 9</p>
        <form method=post action="{'/long-review' if last else f'/long{number + 1}'}">
        <label>Question {number} <input name=q{number} required></label>
        <button type=submit>Next</button></form>"""
PAGES["/long-review"] = """<h2>Review your application</h2>
    <dl><dt>Question 1</dt><dd>Answer 1</dd></dl>
    <form method=post action="/done"><button type=submit>Submit</button></form>"""


@unittest.skipUnless(os.environ.get("JA_TEST_RENDER"),
                     "Set JA_TEST_RENDER for browser tests")
class WalkerStepTests(unittest.TestCase):
    # the walker harness from test_forms, without inheriting its tests
    serve = test_forms.GenericWalkerTests.serve
    run_walker = test_forms.GenericWalkerTests.run_walker

    def setUp(self):
        test_forms.GenericWalkerTests.setUp(self)
        with transaction(self.folder, create=True):  # a candidate folder has its db
            pass
        test_forms.PAGES.update(PAGES)
        self.addCleanup(lambda: [test_forms.PAGES.pop(k, None) for k in PAGES])

    def resolver(self, table):
        return lambda fields: {f["label"]: table[f["label"]]
                               for f in fields if f["label"] in table}

    def test_conditional_reveal_and_dependent_list_fill_in_one_walk(self):
        result = self.run_walker(url=test_forms.BASE + "/cond", resolver=self.resolver({
            "Full Name": "Synthetic", "Require sponsorship?": "Yes",
            "Sponsorship details": "Skilled Worker",
            "Country": "United Kingdom", "State": "London"}))
        self.assertEqual("Thank you for applying", result["observation"])
        self.assertIn(b"details=Skilled+Worker", self.posts[0][1])
        self.assertIn(b"state=London", self.posts[1][1])
        session = fillsession.get(self.folder, "app-1")
        self.assertEqual(2, len(session["steps"]["steps"]))

    def test_validation_format_error_is_put_right_and_advances(self):
        result = self.run_walker(url=test_forms.BASE + "/fix", resolver=self.resolver({
            "Salary expectation": "£40,000", "Email": "synthetic@example.com"}))
        self.assertEqual("Thank you for applying", result["observation"])
        self.assertIn(b"salary=40000", self.posts[-2][1])

    def test_review_mismatch_parks_before_submit(self):
        with self.assertRaisesRegex(ValueError, "FORM_REVIEW.*Email"):
            self.run_walker(url=test_forms.BASE + "/review-bad",
                            resolver=self.resolver({"Email": "synthetic@example.com"}))
        self.assertEqual([], self.begun)
        self.assertNotIn("/done", [path for path, _ in self.posts])

    def test_review_continue_is_never_pressed(self):
        with self.assertRaisesRegex(ValueError, "FORM_REVIEW.*Continue"):
            self.run_walker(url=test_forms.BASE + "/review-next",
                            resolver=self.resolver({"Email": "synthetic@example.com"}))
        self.assertNotIn("/done", [path for path, _ in self.posts])

    def test_add_another_blocks_match_the_profile_entries(self):
        self.package = {**self.package, "history": [
            {"title": "Engineer", "company": "Northwind Ltd"},
            {"title": "Analyst", "company": "Contoso"}]}
        result = self.run_walker(url=test_forms.BASE + "/history",
                                 resolver=self.resolver({}))
        self.assertEqual("Thank you for applying", result["observation"])
        sent = self.posts[-1][1].decode()
        self.assertIn("title1=Engineer", sent)
        self.assertIn("title2=Analyst", sent)
        self.assertIn("employer2=Contoso", sent)

    def test_expiry_between_steps_parks_waiting_with_the_graph(self):
        with self.assertRaisesRegex(ValueError, "NEEDS_ACCOUNT"):
            self.run_walker(url=test_forms.BASE + "/expire1",
                            resolver=self.resolver({"Full Name": "Synthetic"}))
        session = fillsession.get(self.folder, "app-1")
        self.assertEqual("waiting-login", session["state"])
        self.assertEqual(1, len(session["steps"]["steps"]))

    def test_long_form_eight_steps_then_review(self):
        table = {f"Question {n}": f"Answer {n}" for n in range(1, 9)}
        result = self.run_walker(url=test_forms.BASE + "/long1",
                                 resolver=self.resolver(table))
        self.assertEqual("Thank you for applying", result["observation"])
        session = fillsession.get(self.folder, "app-1")
        self.assertGreaterEqual(len(session["steps"]["steps"]), 8)
        self.assertEqual("done", session["state"])


if __name__ == "__main__":
    unittest.main()
