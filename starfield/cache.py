"""Optional Redis cache for sessions and star graphs.

The cache is an optimisation, never an authority.  Every entry carries what it
was derived from, so a stale entry is a miss instead of a wrong answer:

* a session entry lives under its token digest and is invalidated by an explicit
  "dead" tombstone that is written before the row is deleted.  Readers check the
  tombstone on every hit and again before storing, so a reader that raced with a
  logout cannot resurrect the session it just cached.
* a graph entry carries the owner's generation counter; writers bump the counter
  after committing, and a reader that stores an entry with the old generation
  simply produces a miss for the next request.

If Redis is absent, unreachable or slow every helper degrades to "no cache" and
the request takes the SQLite path it always took.  A cache outage must never
turn into a 500.
"""
import json
import os
import random
import sys
import threading

PREFIX = "starfield:cache:"
TTL = 30
SESSION_TTL = 15
# Longer than the session TTL: a tombstone must outlive every entry it can hide.
TOMBSTONE_TTL = 60

_client = None
_lock = threading.Lock()
_warned = [False]


def configure(client):
    """Install a client (tests, or an operator pinning an instance)."""
    global _client
    with _lock:
        _client = client


def client():
    global _client
    if _client is not None:
        return _client
    url = os.environ.get("STARFIELD_REDIS_URL")
    if not url:
        return None
    with _lock:
        if _client is None:
            try:
                # Imported lazily: the standard-library deployment and the
                # contract tests never install the redis package.
                from redis import Redis

                _client = Redis.from_url(url, decode_responses=True,
                                         socket_timeout=0.5,
                                         socket_connect_timeout=0.5)
            except Exception as error:  # missing package, bad URL
                if not _warned[0]:
                    _warned[0] = True
                    print("starfield: STARFIELD_REDIS_URL is set but the cache "
                          "is unusable (%s); continuing without it" % (error,),
                          file=sys.stderr)
                return None
        return _client


def enabled():
    return client() is not None


def _ttl(seconds):
    """Expire a little early, by a random amount.

    Every request that stores the same subject at the same moment would
    otherwise expire at the same moment, and the next burst of traffic would
    all miss together and hit SQLite together.  Jitter (always downward, so a
    value never outlives the constant the tests and the docs promise) spreads
    the refill over a fifth of the window at no extra query cost.
    """
    seconds = int(seconds)
    if seconds <= 1:
        return max(1, seconds)
    return max(1, seconds - random.randint(0, max(1, seconds // 5)))


def _call(operation, default=None):
    connection = client()
    if connection is None:
        return default
    try:
        return operation(connection)
    except Exception:
        # A cache must never fail a request; the caller falls back to SQL.
        return default


def get(name):
    return _call(lambda connection: connection.get(PREFIX + name))


def exists(name):
    return bool(_call(lambda connection: connection.exists(PREFIX + name)))


def delete(name):
    _call(lambda connection: connection.delete(PREFIX + name))


def store(name, value, ttl=TTL):
    try:
        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError):
        # Encoding happens here rather than inside the connection so an
        # unserialisable value is a miss, never a 500.
        return
    _call(lambda connection: connection.set(PREFIX + name, encoded, ex=_ttl(ttl)))


def load(name):
    raw = get(name)
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return None


def generation(key):
    """A per-subject counter; bumping it invalidates every entry that quotes it."""
    raw = get("gen:" + key)
    try:
        return int(raw or 0)
    except (TypeError, ValueError):
        return 0


def bump(key):
    _call(lambda connection: connection.incr(PREFIX + "gen:" + key))


def mark_dead(name):
    """Remember that an entry was invalidated, without depending on a delete.

    Redis SET with an expiry is what the tombstone is: cheap, shared by every
    worker, and it outlives the entry it masks.
    """
    _call(lambda connection: connection.set(PREFIX + "dead:" + name, "1",
                                            ex=_ttl(TOMBSTONE_TTL)))


def is_dead(name):
    return exists("dead:" + name)


def reset():
    """Tests only: forget the client and the warning latch."""
    global _client
    with _lock:
        _client = None
    _warned[0] = False
