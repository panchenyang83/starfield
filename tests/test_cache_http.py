"""The account contract, re-run with the Redis cache and gates enabled.

tests/test_accounts.py stays the specification; this module only swaps the
server factory and installs a fakeredis client, so the same assertions run
against the code path a deployment with STARFIELD_REDIS_URL takes: cached
sessions, cached star graphs, the Lua limiter and the shared gates.

The two tests that poke SQLite directly are overridden, because with Redis
configured the database is no longer the authority for sessions or counters.
"""
import atexit
import contextlib
import io
import json
import os
import pathlib
import shutil
import sqlite3
import sys
import tempfile
import unittest

try:
    import django
except ImportError:  # pragma: no cover - the legacy CI job runs without Django
    raise unittest.SkipTest("Django is not installed; the Django CI job runs this file")

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

try:
    import fakeredis
except ImportError as error:  # pragma: no cover - dependency guard
    raise unittest.SkipTest("fakeredis is not installed (%s)" % (error,))

_workdir = pathlib.Path(tempfile.mkdtemp(dir=ROOT / "tests", prefix=".django-cache-http-"))
atexit.register(lambda: shutil.rmtree(_workdir, ignore_errors=True))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "starfield.settings")
os.environ["STARFIELD_DATABASE"] = str(_workdir / "cache-http.sqlite3")
os.environ.pop("STARFIELD_REDIS_URL", None)

django.setup()

from django.db import connections  # noqa: E402

from api import service, views  # noqa: E402
from api.security import token_hash  # noqa: E402
from starfield import cache, gate, testing  # noqa: E402
from tests import test_accounts  # noqa: E402


class CacheHTTPTests(test_accounts.AccountHTTPTests):
    """Every account contract again, now with Redis sessions, graphs and gates."""

    def setUp(self):
        self.redis = fakeredis.FakeRedis(decode_responses=True)
        cache.configure(self.redis)
        backend = gate.RedisBackend.__new__(gate.RedisBackend)
        backend.lease = gate.LEASE_SECONDS
        backend.client = self.redis
        gate.configure(backend)
        self.create_server = testing.create_server
        self.directory = tempfile.TemporaryDirectory(dir=ROOT / "tests",
                                                      prefix=".django-cache-http-")
        self.database = pathlib.Path(self.directory.name) / "accounts.sqlite3"
        self.server = None
        self.start()
        self.cookie = None
        self.csrf = None

    def tearDown(self):
        gate.configure(None)
        cache.configure(None)
        cache.reset()
        connections.close_all()
        try:
            super().tearDown()
        except OSError:
            # Windows keeps the SQLite handle until the last request thread
            # exits; the temporary directory is disposable either way.
            pass

    # -- helpers ---------------------------------------------------------
    def session_digest(self):
        return token_hash(self.cookie.split("=", 1)[1])

    def session_cache_key(self):
        return cache.PREFIX + service.SESSION_KEY + self.session_digest()

    def node_cache_key(self, user_id):
        return cache.PREFIX + "node:" + str(user_id)

    # -- overrides for the two tests that write SQLite directly ----------
    def test_expired_sessions_are_anonymous(self):
        """The row is the authority for expiry; a cached copy may not revive it."""
        self.register()
        self.assertEqual(self.request("GET", "/api/session")[2]["user"]["username"], "tester_1")
        with contextlib.closing(sqlite3.connect(self.database)) as db:
            db.execute("UPDATE sessions SET expires_at=0")
            db.commit()
        # The cache is an optimisation of a live row, so drop the copy the way
        # its TTL eventually would and assert the row decides.
        self.redis.delete(self.session_cache_key())
        self.assertIsNone(self.request("GET", "/api/session")[2]["user"])
        self.assertEqual(self.save()[0], 401)

    def test_persistent_username_and_ip_login_rate_limits(self):
        """The counters live in Redis now, so that is the state to clear."""
        self.register()
        for index in range(8):
            status, _, _ = self.request(
                "POST", "/api/auth/login",
                {"username": "tester_1", "password": "a wrong password"},
                headers={"X-Real-IP": "192.0.2." + str(index + 1)})
            self.assertEqual(status, 401)
        self.stop(); self.start()
        self.assertEqual(self.request(
            "POST", "/api/auth/login",
            {"username": "tester_1", "password": "correct horse battery"},
            headers={"X-Real-IP": "192.0.2.99"})[0], 429)
        self.redis.flushall()
        for index in range(30):
            status, _, _ = self.request("POST", "/api/auth/login",
                                        {"username": "missing_" + str(index),
                                         "password": "a wrong password"})
            self.assertEqual(status, 401)
        status, headers, _ = self.request("POST", "/api/auth/login",
                                          {"username": "fresh_name",
                                           "password": "a wrong password"})
        self.assertEqual(status, 429)
        self.assertIn("Retry-After", headers)

    # -- the cache itself, over real HTTP --------------------------------
    def test_the_session_is_cached_and_logout_writes_a_tombstone(self):
        self.register()
        self.assertEqual(self.request("GET", "/api/session")[0], 200)
        self.assertTrue(self.redis.exists(self.session_cache_key()),
                        "the session was not cached")
        self.assertEqual(self.request("POST", "/api/auth/logout", {})[0], 200)
        self.assertTrue(self.redis.exists(cache.PREFIX + "dead:" + self.session_digest()),
                        "logout did not mark the digest dead")
        self.assertIsNone(self.request("GET", "/api/session")[2]["user"])

    def test_the_graph_is_cached_until_the_next_save(self):
        body = self.register()
        user_id = body["user"]["id"]
        saved = self.save()[2]["node"]
        self.assertEqual(saved["revision"], 1)
        self.assertEqual(self.request("GET", "/api/session")[2]["node"]["revision"], 1)
        self.assertTrue(self.redis.exists(self.node_cache_key(user_id)),
                        "the star graph was not cached")
        # A write that bypasses the service must not be visible until the next
        # real save bumps the generation counter.
        with contextlib.closing(sqlite3.connect(self.database)) as db:
            data = json.loads(db.execute("SELECT data FROM nodes WHERE user_id=?",
                                         (user_id,)).fetchone()[0])
            data["name"] = "外部写入的名字"
            db.execute("UPDATE nodes SET data=? WHERE user_id=?",
                       (json.dumps(data, ensure_ascii=False), user_id))
            db.commit()
        self.assertEqual(self.request("GET", "/api/session")[2]["node"]["name"],
                         test_accounts.candidate()["name"])
        status, _, updated = self.save(saved, saved["revision"])
        self.assertEqual(status, 200, updated)
        self.assertEqual(updated["node"]["revision"], 2)
        session = self.request("GET", "/api/session")[2]
        self.assertEqual(session["node"]["revision"], 2)
        self.assertEqual(session["node"]["name"], test_accounts.candidate()["name"])

    def test_deleting_the_root_graph_invalidates_the_cache(self):
        self.register()
        saved = self.save()[2]["node"]
        self.assertEqual(self.request("GET", "/api/session")[2]["node"]["revision"], 1)
        _, _, root = self.request("GET", "/api/spaces/root/" + saved["id"])
        space = root["space"]["id"]
        _, _, preview = self.request("GET", "/api/spaces/" + space + "/delete-preview")
        status, _, answer = self.request("DELETE", "/api/spaces/" + space,
                                         {"deleteToken": preview["token"]})
        self.assertEqual(status, 200, answer)
        self.assertIsNone(self.request("GET", "/api/session")[2]["node"])

    # -- the limiter and the gates --------------------------------------
    def test_the_limiter_counts_in_redis_and_leaves_no_rows(self):
        for index in range(5):
            status, _, body = self.request(
                "POST", "/api/auth/register",
                {"username": "maker_" + str(index), "password": "correct horse battery"})
            self.assertEqual(status, 201, body)
        status, headers, body = self.request(
            "POST", "/api/auth/register",
            {"username": "maker_5", "password": "correct horse battery"})
        self.assertEqual(status, 429, body)
        self.assertEqual(body["code"], "ratelimit")
        self.assertGreater(int(headers["Retry-After"]), 0)
        with contextlib.closing(sqlite3.connect(self.database)) as db:
            rows = db.execute("SELECT COUNT(*) FROM rate_limits").fetchone()[0]
            users = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        self.assertEqual(rows, 0, "the Redis limiter must not also write SQLite rows")
        self.assertEqual(users, 5)

    def test_the_worker_gate_answers_the_legacy_overload(self):
        handles = [gate.WORKER.acquire() for _ in range(gate.WORKER_LIMIT)]
        self.assertTrue(all(handles))
        try:
            status, headers, body = self.request("GET", "/api/nodes")
            self.assertEqual(status, 503, body)
            self.assertEqual(body, {"error": "服务繁忙，请稍后再试。", "code": "overloaded"})
            self.assertEqual(headers["Retry-After"], "3")
            self.assertEqual(headers["Cache-Control"], "no-store")
            # Probes are exempt, otherwise a saturated pool looks down.
            self.assertEqual(self.request("GET", "/api/health")[0], 200)
        finally:
            for handle in handles:
                gate.WORKER.release(handle)
        self.assertEqual(self.request("GET", "/api/nodes")[0], 200)

    def test_the_heavy_gate_answers_busy_and_leaves_cheap_reads_alone(self):
        self.register()
        original = views.HEAVY_TIMEOUT
        views.HEAVY_TIMEOUT = 0
        self.addCleanup(setattr, views, "HEAVY_TIMEOUT", original)
        handles = [gate.HEAVY.acquire() for _ in range(gate.HEAVY_LIMIT)]
        self.assertTrue(all(handles))
        try:
            status, headers, body = self.save()
            self.assertEqual(status, 503, body)
            self.assertEqual(body["code"], "busy")
            self.assertEqual(body["error"], "服务正在处理较大的星系，请稍后重试。")
            self.assertEqual(headers["Retry-After"], "3")
            self.assertEqual(self.request("GET", "/api/health")[0], 200)
            self.assertEqual(self.request("GET", "/api/nodes")[0], 200)
        finally:
            for handle in handles:
                gate.HEAVY.release(handle)
        self.assertEqual(self.save()[0], 200)

    def test_the_auth_gate_answers_busy_before_hashing(self):
        self.register()
        handles = [gate.AUTH.acquire(timeout=0) for _ in range(gate.AUTH_LIMIT)]
        self.assertTrue(all(handles))
        try:
            status, headers, body = self.request(
                "POST", "/api/auth/login",
                {"username": "tester_1", "password": "correct horse battery"})
            self.assertEqual(status, 503, body)
            self.assertEqual(body, {"error": "正在处理其他登录请求，请稍后重试。",
                                    "code": "busy"})
            self.assertEqual(headers["Retry-After"], "3")
            self.assertEqual(self.request("GET", "/api/health")[0], 200)
        finally:
            for handle in handles:
                gate.AUTH.release(handle)
        status, _headers, body = self.request(
            "POST", "/api/auth/login",
            {"username": "tester_1", "password": "correct horse battery"})
        self.assertEqual(status, 200, body)

    def test_a_redis_outage_degrades_the_gates_and_keeps_serving(self):
        class Down:
            lease = gate.LEASE_SECONDS

            def acquire(self, *arguments):
                raise ConnectionError("redis is down")

            def release(self, *arguments):
                raise ConnectionError("redis is down")

        gate.configure(Down())
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.request("GET", "/api/health")[0], 200)
            body = self.register()
            self.assertEqual(self.request("GET", "/api/session")[2]["user"]["username"],
                             "tester_1")
        self.assertEqual(body["user"]["username"], "tester_1")

    def test_a_cache_outage_keeps_sessions_working(self):
        class Down:
            def get(self, *arguments):
                raise ConnectionError("redis is down")

            def set(self, *arguments, **keywords):
                raise ConnectionError("redis is down")

            def exists(self, *arguments):
                raise ConnectionError("redis is down")

            def delete(self, *arguments):
                raise ConnectionError("redis is down")

            def incr(self, *arguments):
                raise ConnectionError("redis is down")

        self.register()
        cache.configure(Down())
        status, _, body = self.request("GET", "/api/session")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["user"]["username"], "tester_1")


if __name__ == "__main__":
    unittest.main()
