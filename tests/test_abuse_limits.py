"""Per-IP quotas for the two read-heavy public endpoints.

Search runs a recursive CTE plus LIKE; every gallery row truncates a preview.
nginx caps the burst, but a crawler that stays under it can still saturate the
database, so these two get their own quota.  The quota is counted in Redis only:
the SQLite counter would write a row per request, i.e. turn a crawl into a write
storm on the table the quota is supposed to protect.

STARFIELD_REDIS_URL decides which path runs, so both are exercised here.
"""
import atexit
import os
import pathlib
import shutil
import sys
import tempfile
import threading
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

_workdir = pathlib.Path(tempfile.mkdtemp(dir=ROOT / "tests", prefix=".django-abuse-"))
atexit.register(lambda: shutil.rmtree(_workdir, ignore_errors=True))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "starfield.settings")
os.environ["STARFIELD_DATABASE"] = str(_workdir / "abuse.sqlite3")
os.environ.pop("STARFIELD_REDIS_URL", None)

django.setup()

from django.db import connections  # noqa: E402

from api.models import RateLimit  # noqa: E402
from starfield import cache, gate, testing  # noqa: E402
from tests import test_accounts  # noqa: E402

SEARCH_KEY = "starfield:rl:" + __import__("hashlib").sha256(b"search:ip:127.0.0.1").hexdigest()
GALLERY_KEY = "starfield:rl:" + __import__("hashlib").sha256(b"gallery:ip:127.0.0.1").hexdigest()


class ReadQuotaTests(unittest.TestCase):
    """Search and gallery quotas, over real HTTP, with and without Redis.

    The account contract suite is the specification, but it pokes SQLite
    directly; here only the /api envelope matters, so this reuses its HTTP
    client helper instead of inheriting every case.
    """

    request = test_accounts.AccountHTTPTests.request

    def setUp(self):
        self.redis = fakeredis.FakeRedis(decode_responses=True)
        cache.configure(self.redis)
        self.create_server = testing.create_server
        self.directory = tempfile.TemporaryDirectory(dir=ROOT / "tests",
                                                      prefix=".django-abuse-")
        self.database = pathlib.Path(self.directory.name) / "accounts.sqlite3"
        self.server = None
        self.start()
        self.cookie = None
        self.csrf = None

    def start(self):
        self.server = self.create_server(self.database, test_accounts.ORIGIN, port=0, secure=True)
        self.worker = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.worker.start()

    def tearDown(self):
        if getattr(self, "server", None):
            self.server.shutdown()
            self.server.server_close()
            self.worker.join(3)
            self.server = None
        cache.configure(None)
        cache.reset()
        gate.configure(None)
        # Windows keeps the sqlite file open until every Django connection closes.
        connections.close_all()
        try:
            self.directory.cleanup()
        except OSError:  # pragma: no cover - antivirus or a leaked handle
            pass

    def get(self, path, ip=None):
        headers = {"X-Real-IP": ip} if ip else None
        return self.request("GET", path, headers=headers)

    def test_search_counts_one_request_per_ip(self):
        status, _headers, _body = self.get("/api/search?q=star")
        self.assertEqual(status, 200)
        self.assertEqual(int(self.redis.get(SEARCH_KEY)), 1)
        self.get("/api/search?q=star")
        self.assertEqual(int(self.redis.get(SEARCH_KEY)), 2)

    def test_the_search_quota_answers_429_and_does_not_count_the_rejected_call(self):
        self.redis.set(SEARCH_KEY, 40, ex=60)
        status, headers, body = self.request("GET", "/api/search?q=star")
        self.assertEqual(status, 429)
        self.assertEqual(body["code"], "ratelimit")
        self.assertIn("Retry-After", headers)
        self.assertTrue(1 <= int(headers["Retry-After"]) <= 60)
        # The Lua script checks every bucket before it increments any.
        self.assertEqual(int(self.redis.get(SEARCH_KEY)), 40)

    def test_the_gallery_has_its_own_higher_quota(self):
        status, _headers, _body = self.get("/api/gallery")
        self.assertEqual(status, 200)
        self.assertEqual(int(self.redis.get(GALLERY_KEY)), 1)
        self.assertIsNone(self.redis.get(SEARCH_KEY))
        self.redis.set(GALLERY_KEY, 120, ex=60)
        status, _headers, body = self.request("GET", "/api/gallery")
        self.assertEqual(status, 429)
        self.assertEqual(body["code"], "ratelimit")

    def test_a_different_client_ip_gets_its_own_bucket(self):
        self.redis.set(SEARCH_KEY, 40, ex=60)
        status, _headers, _body = self.get("/api/search?q=star")
        self.assertEqual(status, 429)
        other = "starfield:rl:" + __import__("hashlib").sha256(
            b"search:ip:203.0.113.5").hexdigest()
        status, _headers, _body = self.get("/api/search?q=star", ip="203.0.113.5")
        self.assertEqual(status, 200)
        self.assertEqual(int(self.redis.get(other)), 1)

    def test_without_redis_the_reads_stay_with_nginx_and_write_nothing(self):
        cache.configure(None)
        for _ in range(45):
            status, _headers, _body = self.get("/api/search?q=star")
            self.assertEqual(status, 200)
        self.assertEqual(RateLimit.objects.count(), 0)
        self.assertEqual(self.redis.keys("starfield:rl:*"), [])

    def test_a_broken_redis_makes_the_reads_uncounted_rather_than_failing(self):
        class Broken:
            def __getattr__(self, name):
                raise ConnectionError("redis is down")
        cache.configure(Broken())
        status, _headers, _body = self.get("/api/search?q=star")
        self.assertEqual(status, 200)
        status, _headers, _body = self.get("/api/gallery")
        self.assertEqual(status, 200)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
