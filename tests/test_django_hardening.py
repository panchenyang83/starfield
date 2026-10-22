"""Degradation parity: the legacy service's 503/408 answers must survive.

The legacy process refused work instead of queueing it forever: a fifth
concurrent connection got 503 overloaded, a second large request waited five
seconds and then got 503 busy, and a locked database answered 503 storage.
Those answers are part of the contract the frontend already handles, so the
Django port is tested against the same expectations, at the transport level,
against the real WSGI server.
"""
import atexit
import http.client
import json
import os
import pathlib
import shutil
import sys
import tempfile
import unittest
from unittest import mock

try:
    import django
except ImportError:  # pragma: no cover - the legacy CI job runs without Django
    raise unittest.SkipTest("Django is not installed; the Django CI job runs this file")

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

_workdir = pathlib.Path(tempfile.mkdtemp(dir=ROOT / "tests", prefix=".django-hardening-"))
atexit.register(lambda: shutil.rmtree(_workdir, ignore_errors=True))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "starfield.settings")
os.environ["STARFIELD_DATABASE"] = str(_workdir / "hardening.sqlite3")

django.setup()

from api import http as api_http  # noqa: E402
from api import views as api_views  # noqa: E402
from starfield import testing  # noqa: E402
from tests import test_accounts  # noqa: E402

ORIGIN = test_accounts.ORIGIN


class HardeningHTTPTests(test_accounts.AccountHTTPTests):
    """The account fixture, pointed at the Django server factory."""

    def setUp(self):
        self.create_server = testing.create_server
        self.directory = tempfile.TemporaryDirectory(dir=ROOT / "tests", prefix=".django-hardening-")
        self.database = pathlib.Path(self.directory.name) / "hardening.sqlite3"
        self.server = None
        self.start()
        self.cookie = None
        self.csrf = None

    def tearDown(self):
        from django.db import connections
        connections.close_all()
        try:
            super().tearDown()
        except OSError:
            pass

    def test_worker_gate_answers_overloaded_instead_of_queueing(self):
        # Hold every worker slot, then knock: the legacy service answered a raw
        # 503 with Retry-After instead of accepting an unbounded thread.
        slots = self.server.worker_slots
        taken = 0
        try:
            while slots.acquire(blocking=False):
                taken += 1
            self.assertEqual(taken, testing.WORKER_LIMIT)
            connection = http.client.HTTPConnection(
                "127.0.0.1", self.server.server_address[1], timeout=15)
            try:
                connection.request("GET", "/api/health")
                response = connection.getresponse()
                status = response.status
                headers = {key.lower(): value for key, value in response.getheaders()}
                body = json.loads(response.read())
            finally:
                connection.close()
        finally:
            for _ in range(taken):
                slots.release()
        self.assertEqual(status, 503)
        self.assertEqual(headers.get("retry-after"), "3")
        self.assertEqual(headers.get("content-type"), "application/json; charset=utf-8")
        self.assertEqual(body, {"error": "服务繁忙，请稍后再试。", "code": "overloaded"})

    def test_heavy_route_answers_busy_when_another_large_request_runs(self):
        self.register()
        self.assertTrue(api_views.HEAVY_SLOTS.acquire(blocking=False))
        saved = api_views.HEAVY_TIMEOUT
        api_views.HEAVY_TIMEOUT = 0.05
        try:
            status, headers, body = self.save(revision=None)
        finally:
            api_views.HEAVY_TIMEOUT = saved
            api_views.HEAVY_SLOTS.release()
        self.assertEqual(status, 503)
        self.assertEqual(body["code"], "busy")
        self.assertEqual(body["error"], "服务正在处理较大的星系，请稍后重试。")
        self.assertEqual(headers["Retry-After"], "3")

    def test_database_errors_answer_503_storage_not_500(self):
        from django.db.utils import OperationalError

        def locked(*_args, **_kwargs):
            raise OperationalError("database is locked")

        with mock.patch.object(api_views.service, "list_nodes", locked):
            status, _headers, body = self.request("GET", "/api/nodes")
        self.assertEqual(status, 503)
        self.assertEqual(body, {"error": "数据服务暂时不可用，请稍后再试。", "code": "storage"})

    def test_public_node_list_never_passes_a_viewer(self):
        # A viewer would let an owner see their private children in the public
        # listing; the legacy list is always anonymous.
        self.register()
        self.assertEqual(self.save()[0], 200)
        seen = []
        original = api_views.service.filter_nodes

        def spy(nodes, viewer):
            seen.append(viewer)
            return original(nodes, viewer)

        with mock.patch.object(api_views.service, "filter_nodes", spy):
            status, _headers, body = self.request("GET", "/api/nodes")
        self.assertEqual(status, 200)
        self.assertEqual(seen, [None])
        self.assertEqual([node["name"] for node in body["nodes"]], ["我的数学星系"])


class RequestHardeningTests(unittest.TestCase):
    """Validation that runs before a worker thread reads the body."""

    class Fake:
        method = "PUT"
        COOKIES = {}

        def __init__(self, meta):
            self.META = meta

        def read(self, _length):
            return b""

    def envelope(self, **overrides):
        meta = {"HTTP_ORIGIN": ORIGIN, "CONTENT_TYPE": "application/json",
                "CONTENT_LENGTH": "2", "REMOTE_ADDR": "127.0.0.1"}
        meta.update(overrides)
        return self.Fake(meta)

    def test_content_length_must_be_ascii_digits(self):
        # str.isdigit() also accepts superscript digits that int() rejects; that
        # path used to raise ValueError and answer 500 instead of 400.
        for value in ("\u00b2", "1e3", "-1", " 2", ""):
            with self.assertRaises(api_http.APIError) as caught:
                api_http.read_body(self.envelope(CONTENT_LENGTH=value))
            self.assertEqual(caught.exception.status, 400, value)
            self.assertEqual(caught.exception.code, "invalid_body", value)
            self.assertEqual(caught.exception.message, "请求长度无效。", value)

    def test_read_timeout_answers_408(self):
        class Slow(self.Fake):
            def read(self, _length):
                raise TimeoutError("timed out")

        slow = Slow({"HTTP_ORIGIN": ORIGIN, "CONTENT_TYPE": "application/json",
                     "CONTENT_LENGTH": "2", "REMOTE_ADDR": "127.0.0.1"})
        with self.assertRaises(api_http.APIError) as caught:
            api_http.read_body(slow)
        self.assertEqual(caught.exception.status, 408)
        self.assertEqual(caught.exception.code, "timeout")
        self.assertEqual(caught.exception.message, "提交超时，请重试。")

    def test_full_body_is_still_accepted(self):
        class Tiny(self.Fake):
            def read(self, _length):
                return b"{}"

        tiny = Tiny({"HTTP_ORIGIN": ORIGIN, "CONTENT_TYPE": "application/json",
                     "CONTENT_LENGTH": "2", "REMOTE_ADDR": "127.0.0.1"})
        self.assertEqual(api_http.read_body(tiny), ({}, None))


if __name__ == "__main__":
    unittest.main()
