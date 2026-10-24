"""Atomic rate limiting across worker processes, backed by Redis.

The SQLite limiter in api.service is correct for one process (the write lock
serialises it) but every gunicorn worker opens its own connection, so N workers
allow N times the configured quota.  Counting in Redis with a single script makes
the check-and-increment one round trip and one atomic step, which is what a
quota actually means once there is more than one process.

If Redis is missing or errors out, enforce() returns False and the caller keeps
the SQLite path: a cache outage must not remove the limiter altogether.
"""
import hashlib

from starfield import cache

from .security import APIError

KEY_PREFIX = "starfield:rl:"

# KEYS: one key per bucket.  ARGV: limit, seconds per bucket (same order).
# Rejection happens before any INCR, matching the SQLite version, which also
# checks every bucket before counting the request.
_SCRIPT = """
local n = #KEYS
for i = 1, n do
  local limit = tonumber(ARGV[2 * i - 1])
  local seconds = tonumber(ARGV[2 * i])
  local count = tonumber(redis.call("GET", KEYS[i]) or "0")
  if count >= limit then
    local ttl = tonumber(redis.call("TTL", KEYS[i]))
    if ttl < 0 then ttl = seconds end
    return {0, ttl}
  end
end
for i = 1, n do
  local seconds = tonumber(ARGV[2 * i])
  local count = tonumber(redis.call("INCR", KEYS[i]))
  if count == 1 then
    redis.call("EXPIRE", KEYS[i], seconds)
  end
end
return {1, 0}
"""


def bucket(identity):
    """Same hashed identity the SQLite table stores, so logs never see an IP."""
    return KEY_PREFIX + hashlib.sha256(identity.encode("utf-8")).hexdigest()


def available():
    """True when a shared counter is possible at all.

    Read-only endpoints use this to decide whether to count in Redis or to stay
    with the nginx quota: their SQLite fallback would write a row per request.
    """
    return cache.client() is not None


def enforce(policies):
    """Return True when Redis counted the attempt, False to fall back to SQLite.

    Raises APIError(429) exactly like the SQLite implementation does.
    """
    connection = cache.client()
    if connection is None:
        return False
    keys = [bucket(identity) for identity, _limit, _seconds in policies]
    arguments = []
    for _identity, limit, seconds in policies:
        arguments.extend((limit, seconds))
    try:
        result = connection.eval(_SCRIPT, len(keys), *keys, *arguments)
    except Exception:
        return False
    try:
        allowed = int(result[0])
        retry_after = int(result[1])
    except (TypeError, ValueError, IndexError):
        return False
    if not allowed:
        raise APIError(429, "ratelimit", "尝试过于频繁，请稍后再试。", max(retry_after, 0))
    return True
