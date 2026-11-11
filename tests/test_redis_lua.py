"""The Redis scripts, executed by a real Lua interpreter.

fakeredis evaluates EVAL through lupa, so these tests run the shipped Lua
scripts themselves instead of a Python mirror of them.  They are skipped when
fakeredis or its Lua runtime is unavailable (the plain standard-library
deployment installs neither); the Django CI job installs both.
"""
import contextlib
import hashlib
import io
import os
import pathlib
import sys
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.pop("STARFIELD_REDIS_URL", None)

try:
    import fakeredis
    import lupa  # noqa: F401  (fakeredis needs a Lua runtime for EVAL)
except ImportError:  # pragma: no cover - dependency guard
    fakeredis = None

# Skipped with a decorator rather than a module-level SkipTest, so that naming
# this file explicitly (python -m unittest tests.test_redis_lua) reports skips
# instead of an import error.
requires_redis = unittest.skipUnless(
    fakeredis is not None, "fakeredis with Lua support is not installed (pip install fakeredis lupa)")

from api import limits  # noqa: E402
from api.security import APIError  # noqa: E402
from starfield import cache, gate  # noqa: E402

PASSWORD = "correct horse battery"
POLICY = [("ip:192.0.2.7", 2, 60)]


@requires_redis
class RedisCase(unittest.TestCase):
    """One fakeredis instance per test, installed as the cache client."""

    def setUp(self):
        self.redis = fakeredis.FakeRedis(decode_responses=True)
        cache.configure(self.redis)

    def tearDown(self):
        cache.configure(None)
        cache.reset()


@requires_redis
class LimitScriptTests(RedisCase):
    def test_the_script_allows_the_quota_then_rejects(self):
        self.assertTrue(limits.enforce(POLICY))
        self.assertTrue(limits.enforce(POLICY))
        with self.assertRaises(APIError) as caught:
            limits.enforce(POLICY)
        self.assertEqual(caught.exception.status, 429)
        self.assertEqual(caught.exception.code, "ratelimit")
        self.assertEqual(caught.exception.message, "尝试过于频繁，请稍后再试。")
        self.assertGreaterEqual(caught.exception.retry_after, 1)
        self.assertLessEqual(caught.exception.retry_after, 60)
        key = limits.bucket(POLICY[0][0])
        # The rejected attempt must not have counted: a retry after the window
        # starts from the limit again, exactly like the SQLite implementation.
        self.assertEqual(self.redis.get(key), "2")
        self.assertGreater(self.redis.ttl(key), 0)

    def test_the_bucket_name_is_the_hashed_identity(self):
        expected = "starfield:rl:" + hashlib.sha256(b"ip:192.0.2.7").hexdigest()
        self.assertEqual(limits.bucket("ip:192.0.2.7"), expected)

    def test_every_bucket_is_checked_before_anything_is_counted(self):
        policies = [("ip:192.0.2.7", 5, 60), ("user:someone", 1, 30)]
        self.assertTrue(limits.enforce(policies))
        with self.assertRaises(APIError) as caught:
            limits.enforce(policies)
        self.assertLessEqual(caught.exception.retry_after, 30)
        self.assertEqual(self.redis.get(limits.bucket("ip:192.0.2.7")), "1")
        self.assertEqual(self.redis.get(limits.bucket("user:someone")), "1")

    def test_an_expired_window_allows_the_next_attempt(self):
        policy = [("ip:192.0.2.7", 1, 60)]
        self.assertTrue(limits.enforce(policy))
        with self.assertRaises(APIError):
            limits.enforce(policy)
        self.redis.delete(limits.bucket("ip:192.0.2.7"))
        self.assertTrue(limits.enforce(policy))

    def test_no_policies_is_always_allowed(self):
        self.assertTrue(limits.enforce([]))

    def test_a_broken_client_falls_back_to_sqlite(self):
        class Down:
            def eval(self, *arguments):
                raise ConnectionError("redis is down")

        cache.configure(Down())
        self.assertFalse(limits.enforce(POLICY))

    def test_no_client_falls_back_to_sqlite(self):
        cache.configure(None)
        self.assertFalse(limits.enforce(POLICY))


@requires_redis
class GateScriptTests(RedisCase):
    def setUp(self):
        super().setUp()
        gate.configure(self.redis_backend())

    def tearDown(self):
        gate.configure(None)
        super().tearDown()

    def redis_backend(self):
        backend = gate.RedisBackend.__new__(gate.RedisBackend)
        backend.lease = gate.LEASE_SECONDS
        backend.client = self.redis
        return backend

    def test_the_heavy_gate_holds_its_limit(self):
        held = [gate.HEAVY.acquire() for _ in range(gate.HEAVY_LIMIT)]
        self.assertTrue(all(held))
        self.assertTrue(all(handle[0] == "redis" for handle in held))
        self.assertIsNone(gate.HEAVY.acquire())
        self.assertEqual(self.redis.zcard("starfield:gate:heavy"), gate.HEAVY_LIMIT)
        gate.HEAVY.release(held[0])
        replacement = gate.HEAVY.acquire()
        self.assertIsNotNone(replacement)
        for handle in held[1:] + [replacement]:
            gate.HEAVY.release(handle)

    def test_the_worker_gate_holds_every_slot_the_process_model_allows(self):
        handles = [gate.WORKER.acquire() for _ in range(gate.WORKER_LIMIT)]
        self.assertTrue(all(handles))
        self.assertIsNone(gate.WORKER.acquire())
        gate.WORKER.release(handles[0])
        replacement = gate.WORKER.acquire()
        self.assertIsNotNone(replacement)
        for handle in handles[1:] + [replacement]:
            gate.WORKER.release(handle)

    def test_an_expired_lease_stops_holding_the_slot(self):
        # A worker killed while holding the slot leaves a lease behind; the
        # script must drop leases older than LEASE_SECONDS before counting.
        self.redis.delete("starfield:gate:heavy")
        self.redis.zadd("starfield:gate:heavy", {"dead-worker": 1})
        handle = gate.HEAVY.acquire()
        self.assertIsNotNone(handle)
        self.assertEqual(self.redis.zcard("starfield:gate:heavy"), 1)
        gate.HEAVY.release(handle)

    def test_a_gate_outage_degrades_to_the_process_slot(self):
        class Down:
            lease = gate.LEASE_SECONDS

            def acquire(self, *arguments):
                raise ConnectionError("redis is down")

            def release(self, *arguments):
                raise ConnectionError("redis is down")

        gate.configure(Down())
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            held = [gate.HEAVY.acquire() for _ in range(gate.HEAVY_LIMIT)]
            blocked = gate.HEAVY.acquire()
        self.assertTrue(all(held))
        self.assertTrue(all(handle[0] == "local" for handle in held))
        self.assertIsNone(blocked)  # the per-process limit still holds
        for handle in held:
            gate.HEAVY.release(handle)
        # One warning per outage, not one per request.
        self.assertEqual(stderr.getvalue().count("gate heavy unavailable"), 1)

    def test_the_gate_returns_to_redis_after_the_outage_window(self):
        original = gate.REDIS_RETRY_SECONDS
        gate.REDIS_RETRY_SECONDS = 0.0
        self.addCleanup(setattr, gate, "REDIS_RETRY_SECONDS", original)

        class Down:
            lease = gate.LEASE_SECONDS

            def acquire(self, *arguments):
                raise ConnectionError("redis is down")

            def release(self, *arguments):
                raise ConnectionError("redis is down")

        gate.configure(Down())
        with contextlib.redirect_stderr(io.StringIO()):
            handle = gate.HEAVY.acquire()
        self.assertEqual(handle[0], "local")
        gate.HEAVY.release(handle)
        gate._backend = self.redis_backend()  # Redis came back
        recovered = gate.HEAVY.acquire()
        self.assertIsNotNone(recovered)
        self.assertEqual(recovered[0], "redis")
        gate.HEAVY.release(recovered)

    def test_releasing_a_stale_local_handle_does_not_raise(self):
        class Down:
            lease = gate.LEASE_SECONDS

            def acquire(self, *arguments):
                raise ConnectionError("redis is down")

            def release(self, *arguments):
                raise ConnectionError("redis is down")

        gate.configure(Down())
        with contextlib.redirect_stderr(io.StringIO()):
            handle = gate.HEAVY.acquire()
        gate.configure(None)  # rebuilds the semaphores under the held handle
        gate.HEAVY.release(handle)  # must not raise "released too many times"


@requires_redis
class CacheCommandTests(RedisCase):
    def test_values_round_trip_through_json(self):
        value = {"id": "user-1", "name": "星屿", "children": [{"html": "<h1>几何</h1>"}]}
        cache.store("probe", value, ttl=30)
        self.assertEqual(cache.load("probe"), value)
        self.assertGreater(self.redis.ttl(cache.PREFIX + "probe"), 0)

    def test_an_unserialisable_value_is_a_miss(self):
        cache.store("probe", {"bad": {1, 2, 3}})
        self.assertIsNone(self.redis.get(cache.PREFIX + "probe"))

    def test_tombstones_outlive_the_entries_they_mask(self):
        cache.mark_dead("digest")
        self.assertTrue(cache.is_dead("digest"))
        ttl = self.redis.ttl(cache.PREFIX + "dead:digest")
        self.assertGreater(ttl, cache.SESSION_TTL)
        self.assertLessEqual(ttl, cache.TOMBSTONE_TTL)

    def test_the_generation_counter_only_moves_forward(self):
        self.assertEqual(cache.generation("node:1"), 0)
        cache.bump("node:1")
        cache.bump("node:1")
        self.assertEqual(cache.generation("node:1"), 2)

    def test_a_broken_client_looks_like_a_miss(self):
        class Down:
            def get(self, *arguments):
                raise ConnectionError("redis is down")

            def set(self, *arguments, **keywords):
                raise ConnectionError("redis is down")

            def incr(self, *arguments):
                raise ConnectionError("redis is down")

            def exists(self, *arguments):
                raise ConnectionError("redis is down")

            def delete(self, *arguments):
                raise ConnectionError("redis is down")

        cache.configure(Down())
        self.assertIsNone(cache.load("probe"))
        self.assertFalse(cache.exists("probe"))
        self.assertFalse(cache.is_dead("probe"))
        self.assertEqual(cache.generation("node:1"), 0)
        cache.store("probe", {"a": 1})
        cache.bump("node:1")
        cache.mark_dead("probe")


if __name__ == "__main__":
    unittest.main()
