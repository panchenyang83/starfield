"""Request gates that survive a multi-process deployment.

The old service kept both gates in process memory: four worker threads and one
"heavy" slot, so a burst of logins or 12 MiB saves could not exhaust memory.
Those semaphores still exist, but gunicorn runs several workers, and a slot
taken inside one worker is invisible to the others -- two saves would then
compile their JSON and wait on the database write lock at the same time, which
is exactly what the slot exists to prevent.

When STARFIELD_REDIS_URL is set the slots live in Redis instead.  Each holder
writes a lease with an expiry, so a worker that is killed while holding the
slot stops blocking the gate after LEASE_SECONDS; acquisitions are a single
Lua script, so two workers cannot both see a free slot.

Without Redis (development, the contract tests, a single-process emergency
fallback) the in-process semaphores are used unchanged.
"""
import os
import sys
import threading
import time
import uuid

from . import capacity

# Sized from the deployment, not from the old single-process server: a fixed
# worker limit of four described wsgiref's four threads, but under gunicorn it
# would refuse the fifth of sixteen servable requests.  See starfield/capacity.py.
HEAVY_LIMIT = capacity.heavy_slots()
WORKER_LIMIT = capacity.worker_slots()
# scrypt costs 32 MiB per hash, so the legacy server ran at most two at once.
AUTH_LIMIT = capacity.auth_slots()
LEASE_SECONDS = 60
POLL_SECONDS = 0.05
# How long an unreachable Redis is skipped before the gate tries it again.
REDIS_RETRY_SECONDS = 5.0

# Each acquisition removes the leases of workers that died without releasing
# theirs, counts the live slots and only then takes one, all inside Redis.
_ACQUIRE = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local limit = tonumber(ARGV[2])
local lease = tonumber(ARGV[3])
local token = ARGV[4]
redis.call('ZREMRANGEBYSCORE', key, '-inf', now - lease)
if redis.call('ZCARD', key) >= limit then return 0 end
redis.call('ZADD', key, now, token)
redis.call('PEXPIRE', key, lease * 1000)
return 1
"""

_RELEASE = """
return redis.call('ZREM', KEYS[1], ARGV[1])
"""


class RedisBackend:
    """Slot storage shared by every worker process."""

    def __init__(self, url, lease=LEASE_SECONDS):
        # Imported lazily so the standard-library deployment (and the test
        # suite) never needs the redis package installed.
        from redis import Redis

        self.lease = lease
        self.client = Redis.from_url(url, socket_timeout=1.0, socket_connect_timeout=1.0)

    @staticmethod
    def key(name):
        return "starfield:gate:" + name

    def acquire(self, name, token, limit, now):
        return bool(self.client.eval(_ACQUIRE, 1, self.key(name), now, limit, self.lease, token))

    def release(self, name, token):
        self.client.eval(_RELEASE, 1, self.key(name), token)


_backend = None
_backend_lock = threading.Lock()
_warned = [False]


def configure(backend):
    """Install a backend (tests and odd deployments); None restores local mode."""
    global _backend
    with _backend_lock:
        _backend = backend
    for gate in (AUTH, HEAVY, WORKER):
        gate.reset()


def backend():
    global _backend
    if _backend is not None:
        return _backend
    url = os.environ.get("STARFIELD_REDIS_URL")
    if not url:
        return None
    with _backend_lock:
        if _backend is None:
            try:
                _backend = RedisBackend(url)
            except Exception as error:  # missing package, bad URL
                if not _warned[0]:
                    _warned[0] = True
                    print("starfield: STARFIELD_REDIS_URL is set but unusable (%s); "
                          "falling back to per-process gates" % (error,), file=sys.stderr)
                return None
        return _backend


class Gate:
    """A bounded set of slots, in Redis when configured, else per process."""

    def __init__(self, name, limit, lease=LEASE_SECONDS):
        self.name = name
        self.limit = limit
        self.lease = lease
        self._semaphore = threading.BoundedSemaphore(limit)
        self._lock = threading.Lock()
        self._mode = None
        self._retry_at = 0.0
        self._warned = False

    def reset(self):
        with self._lock:
            self._mode = None
            self._retry_at = 0.0
            self._warned = False
            self._semaphore = threading.BoundedSemaphore(self.limit)

    def _degrade(self, error):
        """Fall back to this process's semaphore instead of refusing service.

        A gate outage used to answer 503 for every request, so a Redis restart
        took the whole site down even though the old per-process gate is a
        perfectly serviceable (if not global) substitute.  The gate now
        degrades, remembers when to try Redis again, and only warns once per
        outage.
        """
        if not self._warned:
            self._warned = True
            print("starfield: gate %s unavailable (%s); using per-process slots"
                  % (self.name, error), file=sys.stderr)
        self._mode = "local"
        self._retry_at = time.monotonic() + REDIS_RETRY_SECONDS

    def _pick(self):
        if self._mode is None:
            self._mode = "redis" if backend() is not None else "local"
        elif self._mode == "local" and self._retry_at and time.monotonic() >= self._retry_at:
            self._retry_at = 0.0
            self._mode = "redis" if backend() is not None else "local"
        return self._mode

    def acquire(self, timeout=0.0):
        """Take a slot, or return None once timeout expires (0 = one attempt)."""
        mode = self._pick()
        token = uuid.uuid4().hex
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            if mode == "local":
                taken = self._semaphore.acquire(blocking=False)
            else:
                try:
                    taken = backend().acquire(self.name, token, self.limit, time.time())
                except Exception as error:
                    # A gate outage must not become an outage of the service: the
                    # per-process semaphore still bounds concurrency, it is just
                    # not shared.  Re-try Redis after REDIS_RETRY_SECONDS.
                    self._degrade(error)
                    mode = "local"
                    taken = self._semaphore.acquire(blocking=False)
            if taken:
                return (mode, token)
            if time.monotonic() >= deadline:
                return None
            time.sleep(min(POLL_SECONDS, max(0.0, deadline - time.monotonic())))

    def release(self, handle):
        if not handle:
            return
        mode, token = handle
        if mode == "local":
            try:
                self._semaphore.release()
            except ValueError:
                # reset() swapped the semaphore while this handle was held
                # (tests, or a reload); the slot went with the old object.
                pass
            return
        try:
            backend().release(self.name, token)
        except Exception:
            pass  # the lease expires on its own


AUTH = Gate("auth", AUTH_LIMIT)
HEAVY = Gate("heavy", HEAVY_LIMIT)
WORKER = Gate("worker", WORKER_LIMIT)


def redis_configured():
    return backend() is not None
