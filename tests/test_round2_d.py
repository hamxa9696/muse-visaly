"""Round 2 slice D: UX/a11y/perf source contracts.

The web/extension/desktop UI has no JS test runner in this repo, so
these pin the behaviours that were fixed (hooks order, polling,
dialog semantics, error states, contrast grounds) at the source
level, the same way test_ux_setup_desktop pins its contracts.
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(name):
    return (ROOT / name).read_text("utf-8")


class ApiPolling(unittest.TestCase):
    def test_body_stall_is_bounded(self):
        api = read("web/src/api.ts")
        # The abort timer is cleared only after the body is read.
        self.assertLess(api.index("await res.json()"),
                        api.index("clearTimeout(timer)"))
        self.assertIn("fromServer", api)

    def test_path_change_not_dropped_and_polling_discipline(self):
        api = read("web/src/api.ts")
        self.assertIn("inFlight.current === path", api)
        self.assertIn("queued.current = true", api)
        self.assertIn("const shared = new Map", api)          # dedupe
        self.assertIn("document.hidden", api)                 # pause
        self.assertIn("visibilitychange", api)
        self.assertIn("2 ** Math.min(failures.current, 3)", api)  # backoff


class FlowHooks(unittest.TestCase):
    def test_no_hook_after_early_return(self):
        flow = read("web/src/components/Flow.tsx")
        card = flow[flow.index("export function FlowCard"):]
        self.assertLess(card.index("useRef"), card.index("if (!find"))


class Dialogs(unittest.TestCase):
    def test_assistant_closed_is_inert(self):
        src = read("web/src/components/Assistant.tsx")
        self.assertIn("inert={!open}", src)
        self.assertIn('role="dialog"', src)
        self.assertIn("opener.current?.focus", src)

    def test_start_run_modal_semantics(self):
        src = read("web/src/components/StartRun.tsx")
        self.assertIn('role="dialog" aria-modal="true"', src)
        self.assertIn("start-run-why", src)        # disabled reason
        self.assertIn("countryName(c)", src)       # no short name map
        self.assertIn('"Escape"', src)
        self.assertIn('"Tab"', src)                # focus trap


class GlobeAndNumbers(unittest.TestCase):
    def test_globe_pauses_and_caps_dpr(self):
        src = read("web/src/components/magic.tsx")
        self.assertIn("IntersectionObserver", src)
        self.assertIn("Math.min(window.devicePixelRatio || 1, 1.5)", src)
        self.assertIn("if (flat || still)", src)   # reduced motion: still
        self.assertIn("Math.max(0, Math.round(latest))", src)  # no -0


class ErrorStates(unittest.TestCase):
    def test_pages_show_load_error_not_empty_or_spinner(self):
        for name in ("web/src/pages/Jobs.tsx", "web/src/pages/Applications.tsx",
                     "web/src/pages/Activity.tsx", "web/src/pages/Profile.tsx",
                     "web/src/pages/Strategy.tsx", "web/src/pages/Replies.tsx",
                     "web/src/pages/Documents.tsx",
                     "web/src/pages/ApplicationDetail.tsx",
                     "web/src/components/Batches.tsx",
                     "web/src/components/Submitted.tsx",
                     "web/src/components/SentView.tsx",
                     "web/src/components/WritingReview.tsx",
                     "web/src/components/FormAnswers.tsx"):
            self.assertIn("LoadError", read(name), name)

    def test_finder_and_layout_catch(self):
        jobs = read("web/src/pages/Jobs.tsx")
        self.assertIn("sourcesError", jobs)
        layout = read("web/src/components/Layout.tsx")
        # Bit 84: Finish set-up is an ActionButton; its failure is
        # shown in plain words, never swallowed.
        finish = layout[layout.index("Finish set-up") - 600:]
        self.assertIn("ActionButton", layout)
        self.assertIn("onError", finish[:600])
        self.assertIn("toast(e.userMessage", finish[:600])


class SetupFlow(unittest.TestCase):
    def test_auto_advance_can_be_stayed(self):
        src = read("web/src/pages/Setup.tsx")
        self.assertIn("Stay here", src)
        self.assertIn("onPointerDownCapture={pauseAdvance}", src)
        # Bit 69: rows are never locked — future steps stay quiet
        # and tapping any row opens its help inside that row.
        self.assertIn("future steps stay quiet", src)
        self.assertIn("aria-expanded", src)

    def test_polling_stops_when_done(self):
        ext = read("web/src/components/ExtensionInstall.tsx")
        self.assertIn("finished ? 0 : 3000", ext)
        writer = read("web/src/components/WriterPicker.tsx")
        self.assertIn("watching ? 4000 : 0", writer)
        answers = read("web/src/components/FormAnswers.tsx")
        self.assertIn("watchingFill ? 4000 : 0", answers)


class DeskAndToasts(unittest.TestCase):
    def test_desk_single_live_region_and_uncontrolled_details(self):
        desk = read("web/src/components/Desk.tsx")
        self.assertEqual(desk.count('aria-live="polite"'), 1)
        self.assertIn("OnceDetails", desk)
        self.assertNotIn("defaultOpen", desk)
        self.assertIn("Save answers lights up", desk)

    def test_error_toasts_persist(self):
        ui = read("web/src/components/ui.tsx")
        self.assertIn('if (item.tone === "error") return;', ui)

    def test_route_titles_and_lazy_pages(self):
        layout = read("web/src/components/Layout.tsx")
        self.assertIn("document.title", layout)
        main = read("web/src/main.tsx")
        self.assertIn('lazyPage(() => import("./pages/Jobs"))', main)
        self.assertIn('aria-label={`${badge} need you`}', layout)


class ContrastGrounds(unittest.TestCase):
    def test_no_white_text_on_light_teal_or_emerald(self):
        for path in (ROOT / "web/src").rglob("*.tsx"):
            src = path.read_text("utf-8")
            self.assertNotIn("bg-emerald-500 text-white", src, str(path))
            self.assertNotIn("bg-teal-600 text-white", src, str(path))
            self.assertNotIn("bg-teal-500 text-white", src, str(path))

    def test_panel_header_ground_darkened(self):
        for name in ("extension/panel.html", "extension/extension.css"):
            self.assertNotIn("#0d9488)", read(name), name)


class ExtensionUi(unittest.TestCase):
    def test_popup_pill_headings_single_primary(self):
        css = read("extension/extension.css")
        self.assertIn("overflow-wrap: anywhere", css)
        self.assertIn("<h1>Visaly</h1>", read("extension/popup.html"))
        popup = read("extension/popup.js")
        self.assertIn("pairingBroken || grantShown", popup)

    def test_panel_focus_preserved_and_targets(self):
        panel = read("extension/panel.js")
        self.assertIn("focusKey", panel)
        html = read("extension/panel.html")
        self.assertIn("min-height: 44px", html)
        self.assertIn("<h1>Visaly</h1>", html)

    def test_options_h1_show_code_advanced_port_focus_banner(self):
        html = read("extension/options.html")
        self.assertIn("<h1>Visaly</h1>", html)
        self.assertIn('id="show-code"', html)
        self.assertIn('id="advanced-port"', html)
        js = read("extension/options.js")
        self.assertIn("banner.focus", js)


class DesktopZoom(unittest.TestCase):
    def test_zoom_persists_in_standard_steps(self):
        swift = read("desktop/macos/Visaly.swift")
        self.assertIn("VisalyPageZoom", swift)
        self.assertIn("zoomSteps", swift)
        self.assertIn("restoreZoom()", swift)
        self.assertNotIn("pageZoom + 0.1", swift)


class ServiceWorkerPrune(unittest.TestCase):
    def test_asset_cache_is_capped(self):
        sw = read("web/public/sw.js")
        self.assertIn("ASSET_LIMIT", sw)
        self.assertIn("pruneAssets", sw)


if __name__ == "__main__":
    unittest.main()
