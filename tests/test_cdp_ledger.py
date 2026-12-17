"""Bit 25: Chromium's real accessibility tree as a fourth ledger witness."""

import os
import time
import unittest

from ja import cdp_a11y, ledger


def ax(role, name, backend, *, ignored=False, value=None, props=None,
       parent=None, node_id=None):
    node = {"nodeId": node_id or str(backend), "ignored": ignored,
            "role": {"value": role}, "name": {"value": name},
            "backendDOMNodeId": backend,
            "properties": [{"name": k, "value": {"value": v}}
                           for k, v in (props or {}).items()]}
    if value is not None:
        node["value"] = {"value": value}
    if parent is not None:
        node["parentId"] = parent
    return node


def dom_root(*nodes):
    return {"nodeName": "HTML", "backendNodeId": 1, "children": list(nodes)}


def dom_node(backend, tag, **attrs):
    flat = []
    for key, value in attrs.items():
        flat += [key, value]
    return {"nodeName": tag, "backendNodeId": backend, "attributes": flat}


class AxEntriesTests(unittest.TestCase):
    def test_mapped_node_merges_and_value_is_never_kept(self):
        inventories = {"dom": [{"id": "L1:INPUT:email", "label": "Email",
                                "type": "email", "expected": ["dom", "a11y", "tab"]}]}
        entries = cdp_a11y.ax_entries(
            [ax("textbox", "Email", 7, value="secret@example.com",
                props={"required": True})],
            dom_root(dom_node(7, "INPUT", name="email", value="secret@example.com",
                              **{"data-visaly-ledger": "L1:INPUT:email"})),
            inventories)
        self.assertEqual(1, len(entries))
        self.assertEqual("L1:INPUT:email", entries[0]["id"])
        self.assertTrue(entries[0]["value_present"])
        self.assertTrue(entries[0]["required"])
        self.assertNotIn("secret@example.com", repr(entries))

    def test_cdp_only_control_parks_as_disagreement(self):
        # a zero-height aria textbox: in-page inventories miss it, CDP sees it
        entries = cdp_a11y.ax_entries(
            [ax("textbox", "Drawn answer", 18, props={"required": True})],
            dom_root(dom_node(18, "DIV", role="textbox")), {})
        got = ledger.reconcile({"dom": [], "a11y": [], "tab": [],
                                "cdp": entries})
        self.assertEqual(["Drawn answer"],
                         [p["label"] for p in got["parked"]])
        self.assertEqual("disagreement", got["parked"][0]["reason_code"])
        self.assertFalse(got["filled_ok"])
        self.assertFalse(got["submit_ok"])
        self.assertEqual(["dom", "a11y", "tab", "cdp"],
                         got["summary"]["witnesses"])

    def test_duplicate_names_stay_separate(self):
        entries = cdp_a11y.ax_entries(
            [ax("textbox", "Reference email", 11, value="a@example.com"),
             ax("textbox", "Reference email", 12)],
            dom_root(), {})
        got = ledger.reconcile({"cdp": entries})
        self.assertEqual(2, got["summary"]["questions"])
        self.assertEqual(1, got["counts"]["filled"])
        self.assertFalse(got["submit_ok"])  # empty twin parked, not hidden

    def test_hidden_and_ignored_nodes_are_not_witnessed(self):
        entries = cdp_a11y.ax_entries(
            [ax("textbox", "Hidden question", 20, ignored=True),
             ax("none", "", 21, ignored=True),
             ax("StaticText", "Email", 22)],
            dom_root(), {})
        self.assertEqual([], entries)

    def test_canvas_signature_and_drawn_box(self):
        entries = cdp_a11y.ax_entries(
            [ax("Canvas", "Signature pad", 30),
             ax("Canvas", "Draw your route", 31),
             ax("Canvas", "", 32)],
            dom_root(), {})
        self.assertEqual(2, len(entries))
        got = ledger.reconcile({"cdp": entries})
        reasons = {p["label"]: p["reason_code"] for p in got["parked"]}
        self.assertEqual("signature", reasons["Signature pad"])
        self.assertEqual("uninspectable", reasons["Draw your route"])
        self.assertFalse(got["submit_ok"])

    def test_radio_group_counts_once_by_parent_name(self):
        entries = cdp_a11y.ax_entries(
            [ax("group", "Need a visa?", 40, node_id="g"),
             ax("radio", "Yes", 41, parent="g", props={"checked": "true"}),
             ax("radio", "No", 42, parent="g", props={"checked": "false"})],
            dom_root(), {})
        got = ledger.reconcile({"cdp": entries})
        self.assertEqual(1, got["summary"]["questions"])
        self.assertEqual(1, got["counts"]["filled"])

    def test_agreeing_cdp_witness_is_not_a_disagreement(self):
        base = {"id": "L1", "label": "Nickname", "type": "text",
                "expected": ["dom", "a11y", "tab"]}
        got = ledger.reconcile({
            "dom": [dict(base)], "a11y": [dict(base)], "tab": [dict(base)],
            "cdp": [dict(base, role="textbox")]})
        self.assertEqual(0, got["summary"]["disagreements"])
        self.assertTrue(got["filled_ok"])  # optional, no answer, dispositioned

    def test_collect_is_gracefully_absent_without_cdp(self):
        class NoCdp:
            class context:
                @staticmethod
                def new_cdp_session(page):
                    raise RuntimeError("CDP is not available")

        self.assertIsNone(cdp_a11y.collect(NoCdp(), {}))


PAGE = """<form>
<label>Email <input name=email required value="a@example.com"></label>
<label>Reference email <input name=ref1></label>
<label>Reference email <input name=ref2></label>
<div role=textbox aria-label="Drawn answer" tabindex=0
     style="width:200px;height:0;overflow:hidden"></div>
<canvas tabindex=0 aria-label="Signature pad" width=200 height=60></canvas>
<div aria-hidden=true><label>Hidden question <input name=hiddenq></label></div>
<fieldset><legend>Do you need a visa?</legend>
<label>Yes <input type=radio name=visa checked></label>
<label>No <input type=radio name=visa></label></fieldset>
<button>Submit application</button></form>"""


@unittest.skipUnless(os.environ.get("JA_TEST_RENDER"),
                     "Set JA_TEST_RENDER for browser tests")
class CdpInABrowserTests(unittest.TestCase):
    def test_real_ax_tree_reconciles_and_is_fast(self):
        from playwright.sync_api import sync_playwright

        from ja import forms

        with sync_playwright() as driver:
            browser = driver.chromium.launch(args=["--no-sandbox"])
            page = browser.new_page()
            page.set_content(PAGE)
            got = page.evaluate(forms.LEDGER_JS, {})
            started = time.perf_counter()
            cdp = cdp_a11y.collect(page, got["inventories"])
            elapsed_ms = (time.perf_counter() - started) * 1000
            self.assertIsNotNone(cdp)
            labels = [e["label"] for e in cdp]
            self.assertIn("Email", labels)
            self.assertIn("Drawn answer", labels)  # in-page witnesses miss it
            self.assertNotIn("Hidden question", labels)
            self.assertNotIn("a@example.com", repr(cdp))
            inventories = dict(got["inventories"], cdp=cdp)
            reconciled = ledger.reconcile(inventories)
            parked = {p["label"]: p for p in reconciled["parked"]}
            self.assertIn("Drawn answer", parked)
            self.assertEqual("disagreement",
                             parked["Drawn answer"]["reason_code"])
            self.assertTrue(any("signature" in p["reason"]
                                for p in reconciled["parked"]))
            self.assertEqual(
                2, sum(1 for e in reconciled["entries"]
                       if e["label"] == "Reference email"))
            self.assertTrue(reconciled["complete"])
            self.assertLess(elapsed_ms, 2000)
            print(f"\nCDP witness: {len(cdp)} entries in {elapsed_ms:.1f} ms")
            browser.close()
