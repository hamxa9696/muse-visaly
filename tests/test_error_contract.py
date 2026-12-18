"""Shared error contract + stale-bundle extension clicks.

Every error response is {"detail": "<plain words>"}: the detail is
always a plain string (never FastAPI's default 422 list echoing the
input, never a dict, never empty), and an unexpected crash leaks
nothing. The three explicit-click extension endpoints accept a
missing explicit flag (an older dashboard bundle already open in the
person's Chrome sends none; the middleware already requires the
dashboard CSRF header) while still refusing unknown keys and a flag
sent as anything but true.
"""

import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from fastapi.testclient import TestClient

from ja import extension_place
from ja.web import app as webapp

HEADERS = {"host": "127.0.0.1:8765", "x-visaly-app": "1"}


def client():
    # No lifespan: no warm-up threads, no data folder touched.
    return TestClient(webapp.app, raise_server_exceptions=False)


class DetailStringTests(unittest.TestCase):
    def assert_plain_detail(self, response, status):
        self.assertEqual(status, response.status_code, response.text)
        body = response.json()
        self.assertIsInstance(body.get("detail"), str, body)
        self.assertTrue(body["detail"].strip(), body)
        return body["detail"]

    def test_422_shape_is_plain_string_without_input_echo(self):
        response = client().get("/api/overview?brief=notabool-secret",
                                headers=HEADERS)
        detail = self.assert_plain_detail(response, 422)
        self.assertIn("brief", detail)
        self.assertNotIn("notabool-secret", response.text)

    def test_422_for_wrong_body_shape_and_bad_json(self):
        http = client()
        self.assert_plain_detail(
            http.post("/api/setup/extension/open", json=["explicit_open"],
                      headers=HEADERS), 422)
        self.assert_plain_detail(
            http.post("/api/setup/guide/done", content=b"{not json",
                      headers={**HEADERS,
                               "content-type": "application/json"}), 422)

    def test_404_and_405_details_are_plain_strings(self):
        http = client()
        self.assertEqual("Not found.", self.assert_plain_detail(
            http.get("/api/no-such-thing", headers=HEADERS), 404))
        self.assert_plain_detail(
            http.post("/api/overview", json={}, headers=HEADERS), 405)

    def test_generic_error_is_plain_and_leaks_nothing(self):
        secret = "boom-secret-123 /home/someone/private token=abc"
        with mock.patch.object(webapp.state, "candidate",
                               side_effect=RuntimeError(secret)):
            response = client().get("/api/overview", headers=HEADERS)
        detail = self.assert_plain_detail(response, 500)
        self.assertEqual(webapp.PLAIN_ERROR, detail)
        self.assertNotIn("boom-secret-123", response.text)
        self.assertNotIn("RuntimeError", response.text)
        self.assertEqual("nosniff",
                         response.headers["x-content-type-options"])

    def test_fail_coerces_any_message_to_plain_string(self):
        cases = [
            ("Plain words.", "Plain words."),
            (["One.", {"msg": "Two."}], "One.; Two."),
            ({"msg": "From a dict."}, "From a dict."),
            (None, webapp.PLAIN_BAD_REQUEST),
            ("", webapp.PLAIN_BAD_REQUEST),
            ({"unexpected": 1}, webapp.PLAIN_BAD_REQUEST),
            (123, "123"),
        ]
        for message, expected in cases:
            with self.assertRaises(HTTPException) as caught:
                webapp.fail(message)
            self.assertIsInstance(caught.exception.detail, str)
            self.assertEqual(expected, caught.exception.detail)

    def test_middleware_value_error_is_plain_string(self):
        def call(error):
            async def call_next(_request):
                raise error

            async def stream():
                yield b"{}"

            request = SimpleNamespace(
                method="POST", headers=dict(HEADERS), stream=stream,
                url=SimpleNamespace(path="/api/documents"))
            return asyncio.run(webapp.local_only(request, call_next))

        response = call(ValueError("Add your CV first."))
        self.assertEqual(400, response.status_code)
        self.assertEqual("Add your CV first.",
                         json.loads(response.body)["detail"])
        response = call(ValueError())
        self.assertEqual(400, response.status_code)
        detail = json.loads(response.body)["detail"]
        self.assertIsInstance(detail, str)
        self.assertTrue(detail.strip())


class StaleBundleExtensionClickTests(unittest.TestCase):
    """Missing explicit flag (stale bundle) still reaches
    extension_place; unknown keys / false flag / missing CSRF header
    do not."""

    ENDPOINTS = [
        ("/api/setup/extension/open", "open_manage_extensions",
         "explicit_open"),
        ("/api/setup/extension/show-folder", "show_folder",
         "explicit_show"),
        ("/api/setup/extension/repair", "repair", "explicit_repair"),
    ]

    def _post(self, path, payload, headers=HEADERS, **kwargs):
        return client().post(path, json=payload, headers=headers, **kwargs)

    def test_open_without_flag_reaches_extension_place(self):
        with mock.patch.object(extension_place, "open_manage_extensions",
                               return_value={"opened": True}) as opened, \
                mock.patch.object(webapp.firstrun, "current",
                                  return_value=(None, None)):
            response = self._post("/api/setup/extension/open", {})
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual({"opened": True}, response.json())
        opened.assert_called_once_with(None, explicit=True)

    def test_all_three_accept_missing_flag_and_true_flag(self):
        for path, name, flag in self.ENDPOINTS:
            for payload in ({}, {flag: True}):
                with mock.patch.object(extension_place, name,
                                       return_value={"ok": True}) as action, \
                        mock.patch.object(webapp.firstrun, "current",
                                          return_value=(None, None)):
                    response = self._post(path, payload)
                self.assertEqual(200, response.status_code,
                                 f"{path} {payload}: {response.text}")
                action.assert_called_once_with(None, explicit=True)

    def test_unknown_keys_and_false_flag_still_refused(self):
        for path, name, flag in self.ENDPOINTS:
            for payload in ({flag: True, "surprise": 1}, {"surprise": 1},
                            {flag: False}, {flag: "yes"}, {flag: None}):
                with mock.patch.object(extension_place, name) as action, \
                        mock.patch.object(webapp.firstrun, "current",
                                          return_value=(None, None)):
                    response = self._post(path, payload)
                self.assertEqual(400, response.status_code,
                                 f"{path} {payload}: {response.text}")
                self.assertIsInstance(response.json()["detail"], str)
                action.assert_not_called()

    def test_missing_flag_still_needs_dashboard_csrf_header(self):
        # The safety case for accepting a missing flag: only Visaly's
        # own dashboard can set x-visaly-app (no CORS preflight is
        # ever granted), so a cross-site page still cannot click.
        with mock.patch.object(extension_place,
                               "open_manage_extensions") as opened:
            response = self._post("/api/setup/extension/open", {},
                                  headers={"host": "127.0.0.1:8765"})
        self.assertEqual(403, response.status_code, response.text)
        self.assertIsInstance(response.json()["detail"], str)
        opened.assert_not_called()


if __name__ == "__main__":
    unittest.main()
