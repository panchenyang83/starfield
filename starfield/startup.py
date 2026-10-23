"""Boot checks shared by gunicorn (starfield/gunicorn_conf.py) and serve.py."""
import os
import pathlib

DEFAULT_ORIGIN = "https://star.wmmath.xin"


def applied(database):
    """True when no migration is pending, False when the schema is missing.

    Looking for api.0001_initial alone stopped being an answer once 0002 added
    the spaces indexes: a database faked into 0001 starts happily and then
    fails at request time on the missing ON CONFLICT unique index.

    Every recorded migration is compared, not just the plan for the current
    leaf nodes: deleting a middle row (say 0003) leaves the later 0004 in
    place, so Django's leaf-targeted plan is empty while the indexes that
    0003 created are still missing.  Any database this cannot inspect (no
    file, no django_migrations) is reported as not ready.
    """
    if not pathlib.Path(database).exists():
        return False
    from django.db import connections
    from django.db.migrations.executor import MigrationExecutor

    try:
        executor = MigrationExecutor(connections["default"])
        applied = set(executor.loader.applied_migrations)
        pending = [key for key in executor.loader.graph.nodes if key not in applied]
    except Exception:
        return False
    return not pending


def configure_site(origin=None, secure=None):
    """Point the API at its public origin; defaults match the deployment."""
    from api.http import SITE

    origin = origin or os.environ.get("STARFIELD_ORIGIN") or DEFAULT_ORIGIN
    if secure is None:
        secure = os.environ.get("STARFIELD_INSECURE") != "1"
    SITE.configure(origin, secure)
    return origin, secure


def assert_ready(database=None):
    """Refuse to start on a database whose schema is behind api/models.py.

    gunicorn calls this from the master process before any worker is forked:
    the old service migrated (created missing tables) on every start, and a
    silent start on a stale schema would answer 500s until somebody notices.
    """
    from django.conf import settings
    from django.db import connections

    database = database or settings.DATABASES["default"]["NAME"]
    try:
        if not applied(database):
            raise SystemExit(
                "database is missing pending migrations: " + str(database) + "\n"
                "run 'python manage.py migrate --fake-initial' once to adopt an "
                "existing database, or run 'python manage.py migrate' for a new one")
    finally:
        connections.close_all()
