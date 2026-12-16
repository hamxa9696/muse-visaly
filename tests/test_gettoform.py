"""Getting to the form (Bit 6): consent banners, overlays, Apply routes."""

import os
import tempfile
import unittest
from pathlib import Path

from ja import gettoform


class RouteClassificationTests(unittest.TestCase):
    def test_cmp_detectors_name_the_platform(self):
        self.assertEqual("onetrust", gettoform.cmp_of("onetrust-banner-sdk"))
        self.assertEqual("cookiebot", gettoform.cmp_of("CybotCookiebotDialog"))
        self.assertEqual("usercentrics", gettoform.cmp_of("usercentrics-root"))
        self.assertEqual("sourcepoint", gettoform.cmp_of("sp_message_container"))
        self.assertEqual("quantcast", gettoform.cmp_of("qc-cmp2-container"))
        self.assertEqual("", gettoform.cmp_of("cookie-banner"))

    def test_route_stops_are_read_from_the_posting(self):
        self.assertEqual("already_applied", gettoform.classify_route(
            "Data Analyst. You have already applied for this job."))
        self.assertEqual("expired", gettoform.classify_route(
            "This job is no longer available."))
        self.assertEqual("expired", gettoform.classify_route(
            "Sorry, this job has expired and is no longer accepting applications."))
        self.assertEqual("expired", gettoform.classify_route(
            "The vacancy you are looking for has been filled."))
        self.assertEqual("age_gate", gettoform.classify_route(
            "Please confirm you are over 18 to continue."))
        self.assertEqual("paywall", gettoform.classify_route(
            "Subscribe to apply for this role."))
        self.assertEqual("geo_wall", gettoform.classify_route(
            "This content is not available in your country."))
        self.assertEqual("", gettoform.classify_route(
            "Data Analyst. Apply now. We use cookies."))

    def test_email_apply_needs_both_words_and_a_mailto(self):
        self.assertEqual("email_apply", gettoform.classify_route(
            "Apply by email with your CV.", ["mailto:Jobs@Northwind.example"]))
        self.assertEqual("", gettoform.classify_route(
            "Apply by email with your CV.", []))
        self.assertEqual("jobs@northwind.example",
                         gettoform.email_of(["mailto:Jobs@Northwind.example?subject=CV"]))

    def test_consent_outcome_is_remembered_per_host(self):
        with tempfile.TemporaryDirectory() as root:
            gettoform.remember_consent(Path(root), "jobs.example.com",
                                       "declined", "onetrust")
            self.assertEqual("declined",
                             gettoform.consent_for(Path(root), "jobs.example.com"))
            self.assertEqual("", gettoform.consent_for(Path(root), "other.example.com"))
            gettoform.remember_consent(Path(root), "jobs.example.com", "invented", "")
            self.assertEqual("declined",
                             gettoform.consent_for(Path(root), "jobs.example.com"))


@unittest.skipUnless(os.environ.get("JA_TEST_RENDER"), "Set JA_TEST_RENDER for browser tests")
class WalkerConsentTests(unittest.TestCase):
    """The automatic walker's consent/overlay handling, in a real browser."""

    def page_with(self, body):
        from playwright.sync_api import sync_playwright  # noqa: PLC0415

        from ja.render import chromium_override  # noqa: PLC0415

        driver = sync_playwright().start()
        self.addCleanup(driver.stop)
        browser = driver.chromium.launch(executable_path=chromium_override())
        self.addCleanup(browser.close)
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.set_content("<title>Job</title><main><h1>Data Analyst</h1>"
                         "<button>Apply now</button>" + body + "</main>")
        return page

    def test_onetrust_manage_toggles_are_turned_off_before_saving(self):
        from ja import forms  # noqa: PLC0415

        page = self.page_with("""
        <div id=onetrust-banner-sdk style="position:fixed;bottom:0;left:0;right:0;background:#eee">
          We use cookies.
          <button onclick="document.body.dataset.said='accepted'">Accept All Cookies</button>
          <button onclick="document.getElementById('prefs').hidden=false">Cookie Settings</button>
          <div id=prefs hidden>
            <label><input type=checkbox checked disabled> Strictly Necessary Cookies</label>
            <label><input type=checkbox id=analytics checked> Analytics Cookies</label>
            <label><input type=checkbox id=marketing checked> Marketing Cookies</label>
            <button onclick="document.body.dataset.said='saved:' +
              document.getElementById('analytics').checked + ':' +
              document.getElementById('marketing').checked;
              document.getElementById('onetrust-banner-sdk').remove()">Confirm My Choices</button>
          </div></div>""")
        pressed = forms.decline_cookies(page)
        self.assertEqual("Confirm My Choices", pressed)
        self.assertEqual("saved:false:false", page.evaluate("document.body.dataset.said"))
        self.assertEqual("declined", forms.last_consent["outcome"])
        self.assertEqual("onetrust", forms.last_consent["cmp"])

    def test_decline_behind_two_manage_layers_is_found(self):
        from ja import forms  # noqa: PLC0415

        page = self.page_with("""
        <div id=CybotCookiebotDialog style="position:fixed;bottom:0;left:0;right:0;background:#eee">
          This site uses cookies.
          <button onclick="document.body.dataset.said='accepted'">Allow all</button>
          <button onclick="document.getElementById('l1').hidden=false">Customize</button>
          <div id=l1 hidden><button onclick="document.getElementById('l2').hidden=false">
            More options</button></div>
          <div id=l2 hidden><button onclick="document.body.dataset.said='declined';
            document.getElementById('CybotCookiebotDialog').remove()">Reject all</button></div>
        </div>""")
        self.assertEqual("Reject all", forms.decline_cookies(page))
        self.assertEqual("declined", page.evaluate("document.body.dataset.said"))

    def test_banner_inside_an_iframe_is_declined(self):
        from ja import forms  # noqa: PLC0415

        page = self.page_with("""
        <iframe id=sp_message_iframe style="position:fixed;bottom:0;left:0;width:100%;height:120px"
          srcdoc="<div id=sourcepoint>We use cookies.
            <button onclick=&quot;parent.document.body.dataset.said='accepted'&quot;>Accept all</button>
            <button onclick=&quot;parent.document.body.dataset.said='declined'&quot;>Reject all</button>
          </div>"></iframe>""")
        page.wait_for_function(
            "() => { const f = document.querySelector('iframe');"
            " return f && f.contentDocument && f.contentDocument.body.innerText.includes('Reject'); }")
        self.assertEqual("Reject all", forms.decline_cookies(page))
        self.assertEqual("declined", page.evaluate("document.body.dataset.said"))

    def test_corner_accept_only_banner_is_left_for_the_candidate(self):
        from ja import forms  # noqa: PLC0415

        page = self.page_with("""
        <div id=cookie-banner style="position:fixed;bottom:10px;right:10px;width:220px;background:#eee">
          We use cookies. <button onclick="document.body.dataset.said='accepted'">OK</button></div>""")
        self.assertIsNone(forms.decline_cookies(page))
        self.assertEqual("", page.evaluate("document.body.dataset.said || ''"))
        self.assertEqual("left-for-candidate", forms.last_consent["outcome"])

    def test_blocking_accept_only_banner_is_answered_so_the_form_opens(self):
        from ja import forms  # noqa: PLC0415

        page = self.page_with("""
        <div id=cookie-banner style="position:fixed;bottom:0;left:0;right:0;background:#eee">
          This website uses cookies.
          <button onclick="document.body.dataset.said='ok';
            document.getElementById('cookie-banner').remove()">OK</button></div>""")
        self.assertEqual("OK", forms.decline_cookies(page))
        self.assertEqual("accepted-blocking", forms.last_consent["outcome"])

    def test_newsletter_overlay_is_dismissed_but_a_form_dialog_is_not(self):
        from ja import forms  # noqa: PLC0415

        page = self.page_with("""
        <div class=newsletter-popup style="position:fixed;inset:100px;background:#fff">
          <h2>Sign up for job alerts</h2><label>Email <input type=email></label>
          <button onclick="this.parentNode.remove();
            document.body.dataset.said='dismissed'">No thanks</button></div>
        <div class=modal role=dialog><h2>Start your application</h2>
          <label>First name <input name=first></label>
          <label>Email <input type=email name=email></label>
          <button onclick="document.body.dataset.said='closed-form'">Close</button></div>""")
        self.assertEqual(1, forms.dismiss_overlays(page))
        self.assertEqual("dismissed", page.evaluate("document.body.dataset.said"))

    def test_route_stops_park_with_a_plain_reason(self):
        from ja import forms  # noqa: PLC0415

        page = self.page_with("")
        for body, kind in (
                ("<p>You have already applied for this job.</p>", "ALREADY_APPLIED"),
                ("<p>This job is no longer available.</p>", "EXPIRED"),
                ("<p>Apply by email: <a href='mailto:jobs@northwind.example'>"
                 "jobs@northwind.example</a></p>", "EMAIL_APPLY"),
                ("<p>Please confirm you are over 18.</p>", "AGE_GATE"),
                ("<p>Subscribe to apply.</p>", "PAYWALL")):
            page.set_content("<main><h1>Data Analyst</h1>" + body + "</main>")
            with self.assertRaisesRegex(ValueError, kind):
                forms.route_stop(page)


if __name__ == "__main__":
    unittest.main()
