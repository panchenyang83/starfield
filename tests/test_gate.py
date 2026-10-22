"""The cross-worker gate: leases, timeouts and the fallback behaviour.

Backend/server.py kept two semaphores in process memory.  gunicorn runs
several workers, so the slots moved into Redis (starfield/gate.py); these
tests drive the lease logic with an in-memory backend and cover the "Redis is
down" path, which must degrade to this process's semaphore -- still bounded,
just not shared -- rather than answering 503 for every request.
"""
import os
import threading
import time
import unittest

from starfield import gate


class FakeBackend:
    """Stands in for Redis: the same lease semantics, no server needed."""

    def __init__(self, lease=60.0):
        self.lease = lease
        self.slots = {}
        self.acquires = 0
        self.releases = 0

    def _sweep(self, name, now):
        self.slots[name] = [entry for entry in self.slots.get(name, [])
                            if entry[0] > now - self.lease]

    def acquire(self, name, token, limit, now):
        self.acquires += 1
        self._sweep(name, now)
        if len(self.slots.get(name, [])) >= limit:
            return False
        self.slots.setdefault(name, []).append((now, token))
        return True

    def release(self, name, token):
        self.releases += 1
        self.slots[name] = [entry for entry in self.slots.get(name, [])
                            if entry[1] != token]


class GateTests(unittest.TestCase):
    def setUp(self):
        self.saved_url = os.environ.pop("STARFIELD_REDIS_URL", None)
        gate.configure(None)

    def tearDown(self):
        gate.configure(None)
        if self.saved_url is not None:
            os.environ["STARFIELD_REDIS_URL"] = self.saved_url

    def test_local_mode_limits_and_recycles_slots(self):
        unit = gate.Gate("local-test", 1)
        handle = unit.acquire()
        self.assertIsNotNone(handle)
        self.assertEqual(handle[0], "local")
        self.assertIsNone(unit.acquire())
        unit.release(handle)
        again = unit.acquire()
        self.assertIsNotNone(again)
        unit.release(again)

    def test_acquire_waits_until_the_timeout_then_gives_up(self):
        unit = gate.Gate("slow", 1)
        handle = unit.acquire()
        started = time.monotonic()
        self.assertIsNone(unit.acquire(timeout=0.2))
        self.assertGreaterEqual(time.monotonic() - started, 0.15)
        unit.release(handle)

    def test_redis_backend_is_shared_between_workers(self):
        backend = FakeBackend()
        gate.configure(backend)
        first = gate.Gate("heavy", 1)
        second = gate.Gate("heavy", 1)
        handle = first.acquire()
        self.assertEqual(handle[0], "redis")
        self.assertIsNone(second.acquire())
        first.release(handle)
        self.assertIsNotNone(second.acquire())
        self.assertGreaterEqual(backend.acquires, 3)
        self.assertEqual(backend.releases, 1)

    def test_a_waiting_request_proceeds_when_the_slot_is_released(self):
        gate.configure(FakeBackend())
        first = gate.Gate("heavy", 1)
        second = gate.Gate("heavy", 1)
        handle = first.acquire()
        timer = threading.Timer(0.1, first.release, args=(handle,))
        timer.start()
        try:
            waited = second.acquire(timeout=2.0)
        finally:
            timer.cancel()
        self.assertIsNotNone(waited)
        second.release(waited)

    def test_an_expired_lease_stops_blocking_the_gate(self):
        # A worker killed while holding the slot must not block it forever:
        # the lease expires instead of waiting for a release that never comes.
        backend = FakeBackend(lease=0.05)
        gate.configure(backend)
        first = gate.Gate("heavy", 1)
        self.assertIsNotNone(first.acquire())
        second = gate.Gate("heavy", 1)
        self.assertIsNone(second.acquire())
        time.sleep(0.1)
        self.assertIsNotNone(second.acquire())

    def test_unreachable_redis_degrades_to_the_local_gate_instead_of_raising(self):
        class Broken:
            def acquire(self, *_args):
                raise RuntimeError("connection refused")

            def release(self, *_args):
                raise RuntimeError("connection refused")

        gate.configure(Broken())
        unit = gate.Gate("heavy", 1)
        # A cache outage used to become a site outage: every request answered
        # 503.  The gate now keeps serving with the per-process semaphore.
        handle = unit.acquire()
        self.assertEqual(handle[0], "local")
        self.assertIsNone(unit.acquire())  # the local limit still applies
        unit.release(handle)
        self.assertIsNotNone(unit.acquire())
        # Releasing a lease the backend never stored must not raise either.
        unit.release(("redis", "token"))

    def test_the_gate_returns_to_redis_once_it_is_reachable_again(self):
        class Broken:
            def acquire(self, *_args):
                raise RuntimeError("connection refused")

            def release(self, *_args):
                pass

        saved = gate.REDIS_RETRY_SECONDS
        gate.REDIS_RETRY_SECONDS = 0.0
        try:
            gate.configure(Broken())
            unit = gate.Gate("heavy", 1)
            first = unit.acquire()
            self.assertEqual(first[0], "local")
            unit.release(first)
            gate.configure(FakeBackend())
            handle = unit.acquire()
        finally:
            gate.REDIS_RETRY_SECONDS = saved
        self.assertEqual(handle[0], "redis")
        unit.release(handle)

    def test_the_auth_gate_bounds_concurrent_hashing(self):
        # scrypt hashes are 32 MiB each; the legacy server allowed two at once
        # per process, and gunicorn multiplied that by its worker count.
        gate.configure(FakeBackend())
        first = gate.AUTH.acquire(timeout=0)
        second = gate.AUTH.acquire(timeout=0)
        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        self.assertIsNone(gate.AUTH.acquire(timeout=0))
        gate.AUTH.release(first)
        gate.AUTH.release(second)
        third = gate.AUTH.acquire(timeout=0)
        self.assertIsNotNone(third)
        gate.AUTH.release(third)

    def test_redis_configured_follows_the_backend(self):
        self.assertFalse(gate.redis_configured())
        gate.configure(FakeBackend())
        self.assertTrue(gate.redis_configured())
        gate.configure(None)
        self.assertFalse(gate.redis_configured())


if __name__ == "__main__":
    unittest.main()
