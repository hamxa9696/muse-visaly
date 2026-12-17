"""Bit 27: security audit regression tests.

Each test pins one audit finding: tool-capable writer calls, CSRF on the
localhost API, the helper relay as a general bridge, SSRF from posting
links, local-model endpoints leaving the machine, XML/zip expansion,
path/symlink traversal, upload content checks and secret redaction.
"""

import asyncio
import io
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from ja import discovery, hosts, library, netguard, onboard, sponsors
from ja.web import ahead, handoff


class WriterLockdownTests(unittest.TestCase):
    def test_plain_claude_call_has_no_tools(self):
        config = {"hosts": {"claude": {"small": {}}}}
        args = hosts.command("claude", "small", "prompt", config, Path("out.txt"))
        self.assertIn("--tools", args)
        self.assertEqual("", args[args.index("--tools") + 1])
        self.assertIn("--strict-mcp-config", args)
        self.assertIn("--no-session-persistence", args)

    def test_error_text_is_redacted(self):
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-testsecretvalue"}):
            out = hosts.redact("failed Bearer abcdefgh12345678 key sk-testsecretvalue "
                               "api_key=hunter2hunter2")
        self.assertNotIn("sk-testsecretvalue", out)
        self.assertNotIn("abcdefgh12345678", out)
        self.assertNotIn("hunter2hunter2", out)


class NetguardTests(unittest.TestCase):
    def test_refuses_local_private_and_plain_http(self):
        for url in ("http://example.com/x", "https://127.0.0.1/x",
                    "https://10.0.0.5/x", "https://[::1]/x",
                    "https://localhost/x", "https://user:pw@example.com/x",
                    "https://169.254.169.254/latest/meta-data"):
            with self.assertRaises(ValueError, msg=url):
                netguard.check_public_https(url, resolve=False)

    def test_refuses_name_resolving_private(self):
        fake = [(2, 1, 6, "", ("192.168.1.10", 443))]
        with mock.patch.object(netguard.socket, "getaddrinfo", return_value=fake):
            with self.assertRaises(ValueError):
                netguard.check_public_https("https://jobs.example.com/x")

    def test_local_endpoint_is_localhost_only(self):
        self.assertEqual("http://127.0.0.1:11434", netguard.local_endpoint(None))
        for bad in ("http://192.168.1.5:11434", "https://models.example.com",
                    "http://user:pw@localhost:11434"):
            with self.assertRaises(ValueError, msg=bad):
                netguard.local_endpoint(bad)

    def test_platform_ids_cannot_traverse(self):
        self.assertIsNone(ahead.greenhouse_ids(
            "https://job-boards.greenhouse.io/embed/job_app?for=../etc&token=123"))
        self.assertIsNone(ahead.greenhouse_ids(
            "https://job-boards.greenhouse.io/embed/job_app?for=acme&token=../../x"))
        self.assertIsNone(ahead.greenhouse_ids(
            "https://evilgreenhouse.io/embed/job_app?for=acme&token=123"))
        self.assertIsNone(ahead.recruitee_ids("https://a.b.recruitee.com/o/role"))


class LoaderAllowlistTests(unittest.TestCase):
    def test_loader_relays_only_filler_paths(self):
        self.assertIn("const allowed", handoff.LOADER)
        self.assertIn("sender.id === chrome.runtime.id", handoff.LOADER)
        self.assertNotIn('message.path[0] === "/"', handoff.LOADER)


class MiddlewareTests(unittest.TestCase):
    def _call(self, method, path, headers):
        from ja.web import app

        async def call_next(_request):
            from fastapi.responses import JSONResponse

            return JSONResponse({"ok": True})

        async def stream():
            yield b"{}"

        request = SimpleNamespace(
            method=method, headers=headers, stream=stream,
            url=SimpleNamespace(path=path))
        return asyncio.run(app.local_only(request, call_next))

    def test_dashboard_api_needs_custom_header(self):
        base = {"host": "127.0.0.1:8765"}
        self.assertEqual(403, self._call("POST", "/api/run/start", base).status_code)
        self.assertEqual(403, self._call("GET", "/api/overview", base).status_code)
        ok = self._call("GET", "/api/overview", {**base, "x-visaly-app": "1"})
        self.assertEqual(200, ok.status_code)
        self.assertEqual("nosniff", ok.headers["x-content-type-options"])
        self.assertIn("frame-ancestors 'none'", ok.headers["content-security-policy"])

    def test_cross_site_and_oversize_refused(self):
        base = {"host": "127.0.0.1:8765", "x-visaly-app": "1"}
        self.assertEqual(403, self._call(
            "POST", "/api/run/start",
            {**base, "origin": "https://evil.example"}).status_code)
        self.assertEqual(403, self._call(
            "GET", "/api/overview",
            {**base, "sec-fetch-site": "cross-site"}).status_code)
        self.assertEqual(413, self._call(
            "POST", "/api/documents",
            {**base, "content-length": "99000000"}).status_code)


class ExtensionPairingMiddlewareTests(unittest.TestCase):
    """Bit 48: the extension's pairing probe/hello carry a
    chrome-extension:// origin; refusing them as cross-site made pairing
    conclude Visaly was not Visaly and turned a wrong code into a
    misleading 403. Only the three pairing reads are exempt, the Host
    check still applies, and ordinary cross-site calls stay refused."""

    def _call(self, method, path, headers):
        return MiddlewareTests._call(self, method, path, headers)

    def test_extension_pairing_reads_pass_the_guard(self):
        base = {"host": "127.0.0.1:8765",
                "origin": "chrome-extension://abcdefghijklmnopabcdefghijklmnop",
                "sec-fetch-site": "cross-site"}
        for method, path in (("GET", "/"), ("GET", "/api/filler/identity"),
                             ("POST", "/api/filler/hello")):
            self.assertEqual(200, self._call(method, path, base).status_code,
                             f"{method} {path}")
        # ...but nothing else: dashboard APIs and other filler paths with
        # an extension origin and no code stay refused.
        for method, path in (("GET", "/api/overview"),
                             ("POST", "/api/filler/done"),
                             ("POST", "/api/run/start")):
            self.assertEqual(403, self._call(method, path, base).status_code,
                             f"{method} {path}")

    def test_identity_readable_by_launcher_probe(self):
        # Bit 51: the launcher/installer identity probe carries no
        # Origin and no dashboard header; refusing it made a current
        # server look stale and restart proof could never pass. The
        # identity answer is public build proof only.
        reply = self._call("GET", "/api/filler/identity",
                           {"host": "127.0.0.1:8765"})
        self.assertEqual(200, reply.status_code)

    def test_identity_handshake_carries_no_code(self):
        with tempfile.TemporaryDirectory() as root:
            with mock.patch.object(handoff.state, "folder",
                                   return_value=Path(root)):
                identity = handoff.identity()
                code = handoff.token()
        self.assertEqual("Visaly", identity["app"])
        self.assertEqual(handoff.EXTENSION_BUILD, identity["extension_build"])
        self.assertEqual(handoff.PAIRING_PROTOCOL,
                         identity["pairing_protocol"])
        self.assertTrue(identity["pairing_ready"])
        self.assertNotIn(code, str(identity))

    def test_known_never_raises_on_unreadable_token(self):
        with mock.patch.object(handoff, "token",
                               side_effect=OSError("read-only")):
            self.assertFalse(handoff.known("anything"))
            self.assertFalse(handoff.identity()["pairing_ready"])


class ExpansionGuardTests(unittest.TestCase):
    def test_feed_dtd_anywhere_refused(self):
        payload = ("<!-- padding -->\n" * 40) + \
            '<!DOCTYPE rss [<!ENTITY x "y">]><rss></rss>'
        with self.assertRaises(TypeError):
            discovery.feed_rows("teamtailor", payload)

    def test_spreadsheet_member_flood_refused(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as book:
            for index in range(201):
                book.writestr(f"xl/worksheets/sheet{index}.xml", "<x/>")
        with self.assertRaises(ValueError):
            list(sponsors.xlsx_rows(buffer.getvalue()))

    def test_docx_member_flood_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "form.docx"
            with zipfile.ZipFile(path, "w") as book:
                for index in range(2001):
                    book.writestr(f"word/part{index}.xml", "<x/>")
            with self.assertRaises(ValueError):
                onboard.extract_text(path)


class PathGuardTests(unittest.TestCase):
    def test_library_symlink_cannot_escape(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            documents = root / "Documents"
            documents.mkdir()
            outside = root / "secret.txt"
            outside.write_text("secret", "utf-8")
            try:
                (documents / "link.txt").symlink_to(outside)
            except OSError:
                self.skipTest("symlinks unavailable")
            with self.assertRaises(ValueError):
                library.file_path(root, "link.txt")

    def test_upload_content_must_match_name(self):
        from ja.web import vault

        with tempfile.TemporaryDirectory() as folder:
            sources = Path(folder) / "sources"
            sources.mkdir()
            with mock.patch.object(vault, "_sources", return_value=sources):
                import base64

                encoded = base64.b64encode(b"not a pdf").decode()
                with self.assertRaises(ValueError):
                    vault.upload("cv.pdf", encoded)
                with self.assertRaises(ValueError):
                    vault.upload("cv.txt", "!!!not-base64!!!")


if __name__ == "__main__":
    unittest.main()
