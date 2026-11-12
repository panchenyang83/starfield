"""Run the gate, limiter and cache over a real TCP socket.

The other Redis tests drive fakeredis' in-process client, which skips what
production actually does: redis.Redis.from_url() building a connection pool,
redis-py packing EVAL into RESP frames, and a socket that can fail.  This
module starts fakeredis' TCP server, points the production code at it by URL,
and a second case forks worker-like processes so "the slot is shared" is
observed instead of assumed.
"""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
os.environ.pop("STARFIELD_REDIS_URL", None)

try:
    import fakeredis
except ImportError:  # pragma: no cover - the dependency is optional locally
    fakeredis = None

from api import limits
from api.security import APIError
from starfield import cache, gate

requires_redis = unittest.skipUnless(
    fakeredis is not None and hasattr(fakeredis, "TcpFakeServer"),
    "fakeredis with Lua support is not installed (pip install fakeredis lupa)")


def closed_port():
    """A port nothing listens on, so connecting fails the way a dead Redis does."""
    probe = socket.socket()
    try:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]
    finally:
        probe.close()


# The child is a tiny worker: it takes one heavy slot, records that the number
# of holders never passes the shared limit, holds it for a moment and releases.
# More children than slots run at once, so a per-process limit would overshoot.
CHILD = """
import os, sys, time
sys.path.insert(0, sys.argv[1])
from starfield import gate

backend = gate.RedisBackend(os.environ["STARFIELD_WIRE_URL"])
gate.configure(backend)
inside = backend.client
limit = gate.HEAVY_LIMIT
for _ in range(4):
    handle = gate.HEAVY.acquire(timeout=5)
    if handle is None:
        print("timeout")
        sys.exit(7)
    if int(inside.incr("wire:inside")) > limit:
        print("overlap")
        sys.exit(8)
    time.sleep(0.15)
    inside.decr("wire:inside")
    gate.HEAVY.release(handle)
print("ok")
"""


@requires_redis
class WireCase(unittest.TestCase):
    """One TCP server, real clients, per-test flush."""

    @classmethod
    def setUpClass(cls):
        cls.server = fakeredis.TcpFakeServer(("127.0.0.1", 0))
        cls.url = "redis://127.0.0.1:%d/0" % cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        from redis import Redis

        self.raw = Redis.from_url(self.url)
        self.raw.flushall()
        cache.configure(Redis.from_url(self.url, decode_responses=True))
        gate.configure(gate.RedisBackend(self.url))

    def tearDown(self):
        gate.configure(None)
        cache.configure(None)
        cache.reset()
        self.raw.close()

    def test_the_limiter_counts_over_the_wire(self):
        policies = [("ip:203.0.113.7", 2, 60)]
        self.assertTrue(limits.enforce(policies))
        self.assertTrue(limits.enforce(policies))
        with self.assertRaises(APIError) as caught:
            limits.enforce(policies)
        self.assertEqual(caught.exception.status, 429)
        self.assertEqual(caught.exception.code, "ratelimit")
        self.assertEqual(caught.exception.message, "尝试过于频繁，请稍后再试。")
        self.assertGreaterEqual(caught.exception.retry_after, 1)
        self.assertLessEqual(caught.exception.retry_after, 60)
        # The rejection happens before the increment, exactly like the SQL path.
        self.assertEqual(int(self.raw.get(limits.bucket("ip:203.0.113.7"))), 2)
        self.assertGreaterEqual(self.raw.ttl(limits.bucket("ip:203.0.113.7")), 1)

    def test_two_buckets_are_checked_before_either_is_counted(self):
        limits.enforce([("ip:198.51.100.4", 1, 60)])
        with self.assertRaises(APIError):
            limits.enforce([("user:tester_1", 5, 60), ("ip:198.51.100.4", 1, 60)])
        # The username bucket must not have been touched by the rejected attempt.
        self.assertIsNone(self.raw.get(limits.bucket("user:tester_1")))

    def test_the_heavy_slots_are_shared_across_connections(self):
        # More than one: GET /api/session is a heavy request, so a single slot
        # made two people opening the site wait for each other.
        held = [gate.HEAVY.acquire(timeout=0) for _ in range(gate.HEAVY_LIMIT)]
        self.assertTrue(all(held))
        self.assertEqual(self.raw.zcard(gate.RedisBackend.key("heavy")), gate.HEAVY_LIMIT)
        # A freshly built client sees the same leases.
        other = gate.Gate("heavy", gate.HEAVY_LIMIT)
        self.assertIsNone(other.acquire(timeout=0))
        for handle in held:
            gate.HEAVY.release(handle)
        self.assertEqual(self.raw.zcard(gate.RedisBackend.key("heavy")), 0)
        second = other.acquire(timeout=0)
        self.assertIsNotNone(second)
        other.release(second)

    def test_the_auth_slot_is_two_across_connections(self):
        held = [gate.AUTH.acquire(timeout=0) for _ in range(gate.AUTH_LIMIT)]
        self.assertTrue(all(held))
        self.assertEqual(self.raw.zcard(gate.RedisBackend.key("auth")), gate.AUTH_LIMIT)
        self.assertIsNone(gate.AUTH.acquire(timeout=0))
        for handle in held:
            gate.AUTH.release(handle)
        self.assertEqual(self.raw.zcard(gate.RedisBackend.key("auth")), 0)
        again = gate.AUTH.acquire(timeout=0)
        self.assertIsNotNone(again)
        gate.AUTH.release(again)

    def test_a_lease_from_a_killed_worker_expires(self):
        gate.configure(gate.RedisBackend(self.url, lease=1))
        crashed = gate.Gate("wire-lease", 1)
        first = crashed.acquire(timeout=0)
        self.assertIsNotNone(first)
        self.assertIsNone(crashed.acquire(timeout=0))
        time.sleep(1.3)
        second = crashed.acquire(timeout=0)
        self.assertIsNotNone(second)
        crashed.release(second)

    def test_the_cache_round_trips_through_the_socket(self):
        cache.store("sess2:wire", {"id": "u1", "username": "tester_1", "expires": 99})
        self.assertEqual(cache.load("sess2:wire")["username"], "tester_1")
        cache.bump("node:u1")
        cache.bump("node:u1")
        self.assertEqual(cache.generation("node:u1"), 2)
        cache.mark_dead("sess2:wire")
        self.assertTrue(cache.is_dead("sess2:wire"))
        self.assertTrue(cache.get("sess2:wire"))

    def test_a_closed_port_degrades_instead_of_raising(self):
        from redis import Redis

        dead = "redis://127.0.0.1:%d/0" % closed_port()
        gate.configure(gate.RedisBackend(dead))
        handle = gate.HEAVY.acquire(timeout=0)
        self.assertIsNotNone(handle)
        self.assertEqual(handle[0], "local")
        gate.HEAVY.release(handle)
        cache.configure(Redis.from_url(dead, decode_responses=True))
        self.assertIsNone(cache.load("sess:wire"))
        self.assertFalse(cache.enabled() and cache.exists("sess:wire"))
        self.assertFalse(limits.enforce([("ip:203.0.113.9", 5, 60)]))
        # A real socket failure must not leak a Redis handle either.
        self.assertEqual(cache.generation("node:u1"), 0)


@requires_redis
class CrossProcessCase(unittest.TestCase):
    """Two processes, one limit: the reason the gate moved out of the process."""

    @classmethod
    def setUpClass(cls):
        cls.server = fakeredis.TcpFakeServer(("127.0.0.1", 0))
        cls.url = "redis://127.0.0.1:%d/0" % cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_two_workers_never_exceed_the_shared_heavy_limit(self):
        env = dict(os.environ, STARFIELD_WIRE_URL=self.url)
        # Redirect to files instead of pipes: a sandboxed Windows host denies
        # CreatePipe to the test runner, and files work everywhere.
        workdir = tempfile.mkdtemp(prefix="wire-child-")
        children = []
        try:
            for index in range(gate.HEAVY_LIMIT + 1):
                out_path = os.path.join(workdir, "out%d.txt" % index)
                err_path = os.path.join(workdir, "err%d.txt" % index)
                with open(out_path, "w") as out, open(err_path, "w") as err:
                    children.append((subprocess.Popen(
                        [sys.executable, "-c", CHILD, ROOT],
                        cwd=ROOT, env=env, stdout=out, stderr=err), out_path, err_path))
            results = []
            for child, out_path, err_path in children:
                child.wait(timeout=60)
                with open(out_path) as out, open(err_path) as err:
                    results.append((child.returncode, out.read().strip(), err.read().strip()))
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
        for code, out, err in results:
            self.assertEqual(code, 0, "child failed: %s %s" % (out, err))
            self.assertEqual(out, "ok")
        # Both children really ran: each took the slot four times.
        from redis import Redis
        raw = Redis.from_url(self.url)
        try:
            self.assertEqual(int(raw.get("wire:inside") or 0), 0)
        finally:
            raw.close()


if __name__ == "__main__":
    unittest.main()