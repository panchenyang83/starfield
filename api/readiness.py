"""Readiness probe: can this instance serve traffic, not just stay alive?

/api/health is liveness -- the process answers, so it is running.  Readiness is
the question an operator actually has after a deploy, a disk warning or a Redis
restart: can this instance read *and* write the database, are the migrations
applied, is there room for the next upload, and is the optional Redis layer
reachable?

Core checks decide the status code (503 when they fail).  Redis is optional by
design: the request gates degrade to per-process semaphores and the limiter
falls back to SQLite, so a dead Redis reports "degraded" with 200 -- never 503,
which would make a load balancer pull a perfectly serviceable instance.
"""
import os
import shutil
import sqlite3
from pathlib import Path
from urllib.parse import quote

from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from starfield import cache

DISK_MIN_BYTES = 512 * 1024 * 1024
DISK_MIN_RATIO = 0.03
PROBE_TIMEOUT = 0.5

#: Facts about the host that must not reach the public internet.
LOCAL_ADDRESSES = ("127.0.0.1", "::1", "localhost")


def database_path():
    return Path(connection.settings_dict["NAME"])


def is_local(request):
    """True when the request came straight to the loopback socket.

    nginx sets X-Forwarded-For, so a proxied public request never looks local
    even though REMOTE_ADDR is 127.0.0.1 by the time Django sees it.
    """
    if request.META.get("HTTP_X_FORWARDED_FOR"):
        return False
    return (request.META.get("REMOTE_ADDR") or "") in LOCAL_ADDRESSES


def _probe_database(path):
    """Read, then take the write lock and give it straight back.

    A read-only probe passes on a full disk or a read-only mount, which is
    exactly the failure readiness exists to catch.  A lock held by another
    writer is not a failure -- it means the service is busy working.
    """
    if not path.is_file():
        return "missing", "database file does not exist"
    uri = "file:" + quote(path.as_posix()) + "?mode=rw"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=PROBE_TIMEOUT)
    except sqlite3.Error as error:
        return "error", str(error)
    try:
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("ROLLBACK")
        return "ok", None
    except sqlite3.OperationalError as error:
        if "locked" in str(error) or "busy" in str(error):
            return "busy", str(error)
        return "error", str(error)
    except sqlite3.Error as error:
        return "error", str(error)
    finally:
        conn.close()


def _probe_migrations():
    """Names of migrations the database has not recorded yet."""
    executor = MigrationExecutor(connection)
    plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
    return ["%s.%s" % (migration.app_label, migration.name)
            for migration, backwards in plan if not backwards]


def _probe_disk(path):
    usage = shutil.disk_usage(str(path.parent))
    limit = max(DISK_MIN_BYTES, int(usage.total * DISK_MIN_RATIO))
    state = "ok" if usage.free >= limit else "low"
    return state, {"free_bytes": usage.free, "total_bytes": usage.total,
                   "limit_bytes": limit}


def _probe_uploads():
    """The upload tree must be writable; it is created on the first upload."""
    from .files import database_files_root
    root = database_files_root()
    if not root.exists():
        return "absent", str(root)
    return ("ok" if os.access(root, os.W_OK) else "unwritable"), str(root)


def _probe_redis():
    client = cache.client()
    if client is None:
        return "off", None
    try:
        client.ping()
        return "ok", None
    except Exception as error:  # noqa: BLE001 - a dead cache must not raise here
        return "error", type(error).__name__


def inspect():
    """Run every probe and reduce them to one verdict."""
    path = database_path()
    database, database_detail = _probe_database(path)
    pending = _probe_migrations()
    disk, disk_detail = _probe_disk(path)
    uploads, uploads_detail = _probe_uploads()
    redis, redis_detail = _probe_redis()

    checks = {
        "database": database,
        "migrations": "ok" if not pending else "pending",
        "disk": disk,
        "uploads": uploads,
        "redis": redis,
    }
    # "busy" still means the database works; only a real error blocks traffic.
    core = database in ("ok", "busy") and not pending and disk == "ok"
    optional = {"uploads": ("ok", "absent"), "redis": ("ok", "off")}
    degraded = any(checks[name] not in states for name, states in optional.items())

    if not core:
        status = "down"
    elif degraded:
        status = "degraded"
    else:
        status = "ok"
    return {
        "ok": core,
        "status": status,
        "checks": checks,
        "detail": {
            "database": {"path": str(path), "state": database, "reason": database_detail},
            "migrations": {"pending": pending},
            "disk": disk_detail,
            "uploads": {"path": uploads_detail},
            "redis": {"state": redis, "reason": redis_detail},
        },
    }
