"""Session/graph caching and the Redis-backed limiter.

The tests run against a real SQLite file plus an in-process Redis stand-in,
so they exercise the same code paths the deployment uses while CI keeps
working without a Redis server (the limiter then falls back to SQLite).
"""
import atexit
import hashlib
import json
import os
import pathlib
import shutil
import tempfile
import time
import unittest
import uuid

try:
    import django
except ImportError:  # pragma: no cover - legacy CI runs without Django
    raise unittest.SkipTest("Django is not installed; the Django CI job runs this file")

ROOT = pathlib.Path(__file__).resolve().parents[1]
_workdir = pathlib.Path(tempfile.mkdtemp(dir=ROOT / "tests", prefix=".django-cache-"))
atexit.register(lambda: shutil.rmtree(_workdir, ignore_errors=True))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "starfield.settings")
os.environ["STARFIELD_DATABASE"] = str(_workdir / "cache.sqlite3")
os.environ.pop("STARFIELD_REDIS_URL", None)

django.setup()

from django.db import connections  # noqa: E402

from api import limits, service  # noqa: E402
from api.models import DeletedNode, Node, RateLimit, Session, User  # noqa: E402
from api.security import APIError, hash_password  # noqa: E402
from starfield import cache  # noqa: E402
from starfield.testing import configure_database  # noqa: E402

NODE = {"name": "星屿", "bio": "", "cluster": "math", "tags": [], "children": []}
PASSWORD = "correct horse battery staple"


class FakeRedis:
    """Enough of the Redis protocol for the cache, with real expiries."""

    def __init__(self):
        self.data = {}
        self.calls = []

    def _live(self, key):
        entry = self.data.get(key)
        if entry is None:
            return None
        if entry[1] is not None and entry[1] <= time.time():
            del self.data[key]
            return None
        return entry

    def _observe(self, name):
        self.calls.append(name)

    def get(self, key):
        self._observe("get")
        entry = self._live(key)
        return entry[0] if entry else None

    def set(self, key, value, ex=None):
        self._observe("set")
        self.data[key] = [value, None if ex is None else time.time() + ex]
        return True

    def exists(self, key):
        self._observe("exists")
        return 1 if self._live(key) else 0

    def delete(self, key):
        self._observe("delete")
        had = self._live(key) is not None
        self.data.pop(key, None)
        return 1 if had else 0

    def incr(self, key):
        self._observe("incr")
        entry = self._live(key)
        value = int(entry[0]) + 1 if entry else 1
        expiry = entry[1] if entry else None
        self.data[key] = [str(value), expiry]
        return value

    def ttl(self, key):
        entry = self._live(key)
        if entry is None:
            return -2
        if entry[1] is None:
            return -1
        return max(int(entry[1] - time.time()), 0)

    def expire(self, key, seconds):
        entry = self._live(key)
        if entry is None:
            return 0
        self.data[key] = [entry[0], time.time() + seconds]
        return 1

    def eval(self, script, count, *arguments):
        """Mirror of the shipped Lua script, so wiring and semantics both run."""
        keys, rest = arguments[:count], arguments[count:]
        pairs = [(int(rest[2 * index]), int(rest[2 * index + 1])) for index in range(count)]
        for key, (limit, seconds) in zip(keys, pairs):
            count_now = int(self.get(key) or 0)
            if count_now >= limit:
                ttl = self.ttl(key)
                if ttl < 0:
                    ttl = seconds
                return [0, ttl]
        for key, (_limit, seconds) in zip(keys, pairs):
            if self.incr(key) == 1:
                self.expire(key, seconds)
        return [1, 0]


class BrokenRedis:
    """A client that is configured but cannot answer."""

    def _fail(self, *args, **kwargs):
        raise ConnectionError("redis is down")

    get = set = exists = delete = incr = ttl = expire = eval = _fail


class CacheUnitTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeRedis()
        cache.configure(self.fake)

    def tearDown(self):
        cache.reset()

    def test_values_round_trip_and_expire(self):
        cache.store("probe", {"a": 1}, ttl=5)
        self.assertEqual(cache.load("probe"), {"a": 1})
        name = cache.PREFIX + "probe"
        self.fake.data[name][1] = time.time() - 1
        self.assertIsNone(cache.load("probe"))

    def test_generation_starts_at_zero_and_bumps(self):
        self.assertEqual(cache.generation("user-1"), 0)
        cache.bump("user-1")
        cache.bump("user-1")
        self.assertEqual(cache.generation("user-1"), 2)

    def test_tombstones_outlive_the_entry_they_mask(self):
        cache.mark_dead("digest")
        self.assertTrue(cache.is_dead("digest"))
        self.assertGreater(cache.TOMBSTONE_TTL, cache.SESSION_TTL)

    def test_a_disabled_cache_is_a_no_op(self):
        cache.reset()
        self.assertFalse(cache.enabled())
        cache.store("probe", {"a": 1})
        self.assertIsNone(cache.load("probe"))

    def test_a_broken_cache_never_raises(self):
        cache.configure(BrokenRedis())
        self.assertIsNone(cache.load("probe"))
        cache.store("probe", {"a": 1})
        self.assertFalse(cache.is_dead("probe"))
        self.assertEqual(cache.generation("probe"), 0)


class DatabaseCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        configure_database(os.environ["STARFIELD_DATABASE"])

    @classmethod
    def tearDownClass(cls):
        connections.close_all()

    def setUp(self):
        self.fake = FakeRedis()
        cache.configure(self.fake)
        for model in (Session, Node, DeletedNode, RateLimit, User):
            model.objects.all().delete()

    def tearDown(self):
        cache.reset()

    def account(self):
        token = service.register("cache-" + uuid.uuid4().hex[:8], "cache-" + uuid.uuid4().hex[:8],
                                 hash_password(PASSWORD))
        return token, service.current_user(token)["id"]


class SessionCacheTests(DatabaseCase):
    def test_a_cached_session_survives_a_row_deleted_behind_its_back(self):
        token, user_id = self.account()
        self.assertEqual(service.session_user(token).id, user_id)
        Session.objects.all().delete()
        self.assertEqual(service.session_user(token).id, user_id)
        cache.reset()
        self.assertIsNone(service.session_user(token))

    def test_the_session_entry_carries_the_principal_fields(self):
        """A cached session must answer the same responsibility questions."""
        from api import responsibility
        from api.security import token_hash

        token, user_id = self.account()
        self.assertIsNotNone(service.session_user(token))
        entry = cache.load(service.SESSION_KEY + token_hash(token))
        self.assertEqual(entry["id"], user_id)
        self.assertEqual(entry["status"], "active")
        self.assertEqual(entry["account_kind"], "human")
        self.assertIsNone(entry["primary_user_id"])
        # The previous release wrote "sess:" and knew nothing about these
        # fields; an entry from it must read as a miss, not as a user
        # without a principal.
        self.assertIsNone(cache.load("sess:" + token_hash(token)))

        User.objects.filter(id=user_id).update(status="suspended")
        Session.objects.all().delete()
        stale = service.session_user(token)  # still served from the cache
        self.assertIsNotNone(stale)
        self.assertEqual(stale.status, "active")
        # The gate deliberately reads the row, so the suspension already
        # applies even though the cached copy is fifteen seconds behind.
        self.assertTrue(responsibility.is_suspended(stale))

    def test_logout_wins_over_a_cached_entry(self):
        token, _user = self.account()
        self.assertIsNotNone(service.session_user(token))
        service.logout(token)
        self.assertIsNone(service.session_user(token))

    def test_a_tombstone_stops_a_reader_from_caching_the_row_it_is_losing(self):
        token, _user = self.account()
        from api.security import token_hash

        digest = token_hash(token)
        self.fake = FakeRedis()
        cache.configure(self.fake)
        cache.mark_dead(digest)
        # The row still exists: this is exactly the window a logout races with.
        self.assertTrue(Session.objects.filter(token_hash=digest).exists())
        self.assertIsNone(service.session_user(token))
        self.assertIsNone(cache.load(service.SESSION_KEY + digest))

    def test_changing_the_password_retires_every_old_session(self):
        token, user_id = self.account()
        self.assertIsNotNone(service.session_user(token))
        stored = User.objects.get(id=user_id).password_hash
        fresh = service.change_password(token, stored, hash_password("new password"))
        self.assertIsNone(service.session_user(token))
        self.assertIsNotNone(service.session_user(fresh))

    def test_pruning_old_sessions_retires_them(self):
        token, user_id = self.account()
        from api.security import new_token, token_hash

        # Second-resolution timestamps would let the original session win the
        # "newest nine" tie-break; make it unambiguously the oldest.
        Session.objects.filter(token_hash=token_hash(token)).update(created_at=1)
        for _index in range(11):
            service.put_session(user_id, new_token())
        self.assertIsNone(service.session_user(token))
        self.assertLessEqual(Session.objects.filter(user_id=user_id).count(), 10)
        self.assertTrue(cache.is_dead(token_hash(token)))

    def test_a_broken_cache_falls_back_to_the_database(self):
        token, user_id = self.account()
        cache.configure(BrokenRedis())
        self.assertEqual(service.session_user(token).id, user_id)


class GraphCacheTests(DatabaseCase):
    def test_the_cached_graph_is_invalidated_by_its_generation(self):
        token, user_id = self.account()
        self.assertEqual(service.save_node(token, NODE, None)["revision"], 1)
        _user, graph = service.session_state(token)
        self.assertEqual(graph["revision"], 1)
        Node.objects.filter(user_id=user_id).update(data=json.dumps({"revision": 99}))
        # Still the cached copy: the generation has not moved.
        self.assertEqual(service.session_state(token)[1]["revision"], 1)
        cache.bump("node:" + str(user_id))
        self.assertEqual(service.session_state(token)[1]["revision"], 99)
        saved = service.save_node(token, NODE, 1)
        self.assertEqual(saved["revision"], 2)
        self.assertEqual(service.session_state(token)[1]["revision"], 2)

    def test_a_broken_cache_still_serves_the_graph(self):
        token, _user = self.account()
        self.assertEqual(service.save_node(token, NODE, None)["revision"], 1)
        cache.configure(BrokenRedis())
        self.assertEqual(service.session_state(token)[1]["revision"], 1)


class RedisLimitTests(DatabaseCase):
    def identity(self):
        return "limit-" + uuid.uuid4().hex

    def test_the_quota_is_counted_in_redis_not_sqlite(self):
        name = self.identity()
        service.apply_rate_limit([(name, 2, 60)])
        service.apply_rate_limit([(name, 2, 60)])
        with self.assertRaises(APIError) as caught:
            service.apply_rate_limit([(name, 2, 60)])
        self.assertEqual(caught.exception.status, 429)
        self.assertEqual(caught.exception.code, "ratelimit")
        self.assertTrue(0 < caught.exception.retry_after <= 60)
        # The SQLite table is untouched: one quota, one authority.
        self.assertFalse(RateLimit.objects.filter(bucket=limits.bucket(name).split(":", 2)[2]).exists())

    def test_the_window_resets_when_the_key_expires(self):
        name = self.identity()
        service.apply_rate_limit([(name, 1, 60)])
        with self.assertRaises(APIError):
            service.apply_rate_limit([(name, 1, 60)])
        self.fake.data[limits.bucket(name)][1] = time.time() - 1
        service.apply_rate_limit([(name, 1, 60)])

    def test_an_unavailable_redis_falls_back_to_sqlite(self):
        name = self.identity()
        cache.configure(BrokenRedis())
        with self.assertRaises(APIError):
            for _attempt in range(3):
                service.apply_rate_limit([(name, 2, 60)])
        bucket = limits.bucket(name).split(":", 2)[2]
        self.assertTrue(RateLimit.objects.filter(bucket=bucket).exists())

    def test_no_cache_at_all_still_limits(self):
        name = self.identity()
        cache.reset()
        with self.assertRaises(APIError):
            for _attempt in range(3):
                service.apply_rate_limit([(name, 2, 60)])
        self.assertTrue(RateLimit.objects.exists())

    def test_the_bucket_name_matches_the_sqlite_table(self):
        self.assertEqual(limits.bucket("1.2.3.4"),
                         "starfield:rl:" + hashlib.sha256(b"1.2.3.4").hexdigest())


if __name__ == "__main__":
    unittest.main()