"""How many concurrent requests this deployment is willing to run.

The old service sized its gates against one process: four worker threads and a
single heavy slot.  Under gunicorn those numbers have to be derived from the
real worker/thread count, because a gate that used to *describe* the server
becomes an arbitrary ceiling that rejects healthy traffic -- four workers with
four threads each can serve sixteen requests, and a global gate of four answers
503 to the twelfth instead of queueing it.

Every value can be pinned with an environment variable, so a small VPS can
choose smaller numbers without editing code:

    STARFIELD_WORKERS       worker processes (default: CPU count, 2..4)
    STARFIELD_THREADS       threads per worker (default: 4)
    STARFIELD_WORKER_LIMIT  shared concurrent-request slots (default: workers*threads)
    STARFIELD_HEAVY_LIMIT   slots for expensive writes (default: 2)
    STARFIELD_AUTH_LIMIT    slots for scrypt-bound auth work (default: 2)
"""
import multiprocessing
import os

DEFAULT_THREADS = 4


def _int(name, default):
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def workers():
    """Processes gunicorn will fork; the same default as starfield/gunicorn_conf.py."""
    return _int("STARFIELD_WORKERS", max(2, min(4, multiprocessing.cpu_count() or 2)))


def threads():
    return _int("STARFIELD_THREADS", DEFAULT_THREADS)


def worker_slots():
    """Concurrent requests the server can actually hold, with a small margin.

    A gate above the thread count would never bite; one well below it throws
    away capacity and answers 503 while a thread sits idle, which is what the
    fixed value of four did on a sixteen-thread deployment.
    """
    return _int("STARFIELD_WORKER_LIMIT", max(4, workers() * threads()))


def heavy_slots():
    """Expensive writes: one JSON compile plus a SQLite write lock at a time.

    Two, not one: a page load reads GET /api/session, which is a heavy request
    (it may serialise an 8 MiB star graph), so one slot made two visitors
    opening the site at the same moment serialise for up to five seconds.
    """
    return _int("STARFIELD_HEAVY_LIMIT", 2)


def auth_slots():
    """scrypt costs 32 MiB per hash; two at once is what the legacy server did."""
    return _int("STARFIELD_AUTH_LIMIT", 2)
