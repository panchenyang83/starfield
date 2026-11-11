"""The access log is the only trail a production incident leaves.

These cases pin the line's shape, the request id header, and the privacy rules:
the query string, cookies and bodies never reach the log.
"""
import json
import os
import unittest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "starfield.settings")
try:
    import django
except ImportError:  # the legacy-only run has no Django installed
    raise unittest.SkipTest("request logging needs Django; skipped in the legacy-only run")
django.setup()

from django.http import HttpResponse  # noqa: E402
from django.test import RequestFactory  # noqa: E402

from api.request_log import RequestLogMiddleware  # noqa: E402


class RequestLogTests(unittest.TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.previous = os.environ.pop("STARFIELD_ACCESS_LOG", None)

    def tearDown(self):
        os.environ.pop("STARFIELD_ACCESS_LOG", None)
        if self.previous is not None:
            os.environ["STARFIELD_ACCESS_LOG"] = self.previous

    def middleware(self, status=200):
        return RequestLogMiddleware(lambda request: HttpResponse(status=status))

    def test_one_line_with_the_contract_fields(self):
        request = self.factory.get("/api/nodes")
        with self.assertLogs("starfield.access", level="INFO") as captured:
            response = self.middleware(200)(request)
        self.assertEqual(len(captured.records), 1)
        record = json.loads(captured.records[0].getMessage())
        self.assertEqual(set(record), {"ts", "req", "method", "path", "status", "ms"})
        self.assertEqual(record["method"], "GET")
        self.assertEqual(record["path"], "/api/nodes")
        self.assertEqual(record["status"], 200)
        self.assertRegex(record["req"], r"^[0-9a-f]{8}$")
        self.assertRegex(record["ts"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        self.assertGreaterEqual(record["ms"], 0)
        self.assertEqual(response["X-Request-Id"], record["req"])

    def test_every_request_gets_its_own_id(self):
        first = self.middleware()(self.factory.get("/api/nodes"))
        second = self.middleware()(self.factory.get("/api/nodes"))
        self.assertNotEqual(first["X-Request-Id"], second["X-Request-Id"])

    def test_the_query_string_and_cookies_never_reach_the_log(self):
        request = self.factory.get("/tools", {"token": "super-secret"}, HTTP_COOKIE="starfield_session=abc", HTTP_X_TOOLS_TOKEN="nope")
        with self.assertLogs("starfield.access", level="INFO") as captured:
            self.middleware()(request)
        line = captured.records[0].getMessage()
        self.assertNotIn("super-secret", line)
        self.assertNotIn("starfield_session=abc", line)
        self.assertNotIn("abc", json.loads(line)["path"])
        self.assertEqual(json.loads(line)["path"], "/tools")

    def test_server_errors_are_logged_at_error_level(self):
        with self.assertLogs("starfield.access", level="ERROR") as captured:
            self.middleware(500)(self.factory.get("/api/me/node"))
        self.assertEqual(captured.records[0].levelname, "ERROR")
        self.assertEqual(json.loads(captured.records[0].getMessage())["status"], 500)

    def test_an_exception_is_logged_and_still_propagates(self):
        def explode(request):
            raise RuntimeError("boom")

        with self.assertLogs("starfield.access", level="ERROR") as captured:
            with self.assertRaises(RuntimeError):
                RequestLogMiddleware(explode)(self.factory.get("/api/me/node"))
        record = json.loads(captured.records[0].getMessage())
        self.assertEqual(record["status"], 500)
        self.assertEqual(record["path"], "/api/me/node")
        self.assertNotIn("boom", captured.records[0].getMessage())

    def test_the_switch_turns_it_off(self):
        os.environ["STARFIELD_ACCESS_LOG"] = "0"
        with self.assertNoLogs("starfield.access", level="INFO"):
            response = self.middleware()(self.factory.get("/api/nodes"))
        self.assertNotIn("X-Request-Id", response.headers)
