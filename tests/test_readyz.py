"""Readiness: the probe that separates "it answers" from "it can work".

A liveness check that only proves the socket is open cannot tell an operator
apart from a full disk, a read-only mount or a database that was never
migrated.  These tests pin the difference down: core failures are 503, optional
failures (Redis, the upload tree) are 200 degraded, and host-level detail never
leaves the loopback socket.
"""
import atexit
import http.client
import json
import os
import pathlib
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
from unittest import mock

try:
    import django
except ImportError:  # pragma: no cover - the legacy CI job runs without Django
    raise unittest.SkipTest("Django is not installed; the Django CI job runs this file")

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

_workdir = pathlib.Path(tempfile.mkdtemp(dir=ROOT / "tests", prefix=".django-readyz-"))
atexit.register(lambda: shutil.rmtree(_workdir, ignore_errors=True))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "starfield.settings")
os.environ["STARFIELD_DATABASE"] = str(_workdir / "readyz.sqlite3")

django.setup()

from api import readiness  # noqa: E402
from starfield import cache, testing  # noqa: E402


class BrokenRedis:
    def ping(self):
        raise ConnectionError("redis is not reachable")


class ReadyHTTPTests(unittest.TestCase):
    """One real WSGI server per test, so the 503 path is exercised end to end."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=ROOT / "tests", prefix=".django-readyz-")
        self.database = pathlib.Path(self.directory.name) / "readyz.sqlite3"
        self.server = testing.create_server(self.database)
        self.port = self.server.server_address[1]
        # make_server only binds and listens; without this thread a client
        # connects and then waits for an answer that never comes.
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        from django.db import connections
        cache.configure(None)
        cache.reset()
        connections.close_all()
        try:
            self.server.shutdown()
            self.server.server_close()
        except OSError:
            pass
        self.thread.join(5)
        self.directory.cleanup()

    def get(self, path="/api/readyz", headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        try:
            connection.request("GET", path, headers=headers or {})
            response = connection.getresponse()
            return response.status, json.loads(response.read() or b"{}"), dict(response.getheaders())
        finally:
            connection.close()

    def test_a_healthy_instance_reports_ok_with_host_detail(self):
        status, body, headers = self.get()
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["checks"]["database"], "ok")
        self.assertEqual(body["checks"]["migrations"], "ok")
        self.assertEqual(body["checks"]["disk"], "ok")
        # A direct loopback call is the operator, so it gets the useful facts.
        self.assertIn("detail", body)
        self.assertIn("free_bytes", body["detail"]["disk"])
        self.assertEqual(headers.get("Cache-Control"), "no-store")
        self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")

    def test_a_proxied_request_never_sees_host_detail(self):
        # nginx sets X-Forwarded-For before proxying, which is how a public
        # request is told apart from an SSH tunnel on the loopback socket.
        status, body, _ = self.get(headers={"X-Forwarded-For": "203.0.113.7"})
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertNotIn("detail", body)
        self.assertNotIn("free_bytes", json.dumps(body))

    def test_a_pending_migration_is_a_hard_failure(self):
        with mock.patch.object(readiness, "_probe_migrations",
                              return_value=["api.0004_never_applied"]):
            status, body, _ = self.get()
        self.assertEqual(status, 503)
        self.assertFalse(body["ok"])
        self.assertEqual(body["status"], "down")
        self.assertEqual(body["checks"]["migrations"], "pending")
        self.assertEqual(body["detail"]["migrations"]["pending"], ["api.0004_never_applied"])

    def test_a_low_disk_is_a_hard_failure(self):
        detail = {"free_bytes": 1024, "total_bytes": 10**9, "limit_bytes": 512 * 1024 * 1024}
        with mock.patch.object(readiness, "_probe_disk", return_value=("low", detail)):
            status, body, _ = self.get()
        self.assertEqual(status, 503)
        self.assertEqual(body["checks"]["disk"], "low")
        self.assertEqual(body["detail"]["disk"]["free_bytes"], 1024)

    def test_a_missing_database_file_is_a_hard_failure(self):
        missing = self.database.parent / "not-here.sqlite3"
        with mock.patch.object(readiness, "database_path", return_value=missing):
            status, body, _ = self.get()
        self.assertEqual(status, 503)
        self.assertEqual(body["checks"]["database"], "missing")

    def test_a_write_lock_is_busy_not_down(self):
        # Another writer holding the lock means the service is working, not
        # broken; a load balancer must not be told to pull the instance.
        holder = sqlite3.connect(str(self.database), timeout=1)
        try:
            holder.execute("BEGIN IMMEDIATE")
            status, body, _ = self.get()
        finally:
            holder.execute("ROLLBACK")
            holder.close()
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["checks"]["database"], "busy")

    def test_a_dead_redis_degrades_without_failing(self):
        cache.configure(BrokenRedis())
        status, body, _ = self.get()
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["status"], "degraded")
        self.assertEqual(body["checks"]["redis"], "error")

    def test_a_live_redis_reports_ok(self):
        class LiveRedis:
            def ping(self):
                return True

        cache.configure(LiveRedis())
        status, body, _ = self.get()
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["checks"]["redis"], "ok")

    def test_an_unwritable_upload_tree_degrades(self):
        with mock.patch.object(readiness, "_probe_uploads",
                              return_value=("unwritable", "/var/lib/starfield/files")):
            status, body, _ = self.get()
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "degraded")
        self.assertEqual(body["checks"]["uploads"], "unwritable")

    def test_health_stays_a_cheap_liveness_answer(self):
        status, body, _ = self.get("/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"ok": True})

    def test_readyz_is_not_a_trailing_slash_alias(self):
        status, body, _ = self.get("/api/readyz/")
        self.assertEqual(status, 404)
        self.assertEqual(body["code"], "not_found")
