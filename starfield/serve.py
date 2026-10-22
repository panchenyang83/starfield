"""Run the Django API on a plain WSGI server.

The project stays standard-library only: gunicorn is deliberately not a
dependency, so the systemd unit starts this module instead of runserver (a
development tool, single threaded and unsuited to production).  The server
class and request handler are the same ones the contract tests drive, so the
process that runs in production is the transport the tests exercise.

Usage:
    python starfield/serve.py --database /var/lib/starfield/starfield.sqlite3
    python starfield/serve.py --database var/dev.sqlite3 --dev --migrate
"""
import argparse
import ipaddress
import os
import pathlib
import signal
import sys
from urllib.parse import urlsplit
from wsgiref.simple_server import WSGIRequestHandler

DEFAULT_ORIGIN = "https://star.wmmath.xin"

# `python starfield/serve.py` puts starfield/ on sys.path, not the repository
# root where manage.py lives; make the package importable and pick the settings
# module the same way manage.py does.
ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "starfield.settings")


def check_origin(origin, secure):
    """Refuse anything that is not an exact origin for the chosen scheme."""
    parsed = urlsplit(origin)
    if (parsed.scheme != ("https" if secure else "http") or not parsed.hostname or
            parsed.path or parsed.query or parsed.fragment or
            parsed.username or parsed.password or origin.endswith("/")):
        raise SystemExit("origin must be an exact HTTPS origin without a trailing "
                         "slash (HTTP in dev): " + origin)
    if not secure and parsed.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise SystemExit("a development origin must be loopback: " + origin)


def check_host(host):
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        raise SystemExit("host must be a loopback IP address: " + host) from None
    if not loopback:
        raise SystemExit("the API must bind to a loopback address behind Nginx: " + host)


def applied(database):
    """True when 0001_initial is recorded, False when the schema is missing."""
    import sqlite3
    if not pathlib.Path(database).exists():
        return False
    with sqlite3.connect(database) as db:
        rows = db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='django_migrations'"
        ).fetchall()
        if not rows:
            return False
        return db.execute(
            "SELECT 1 FROM django_migrations WHERE app='api' AND name='0001_initial'"
        ).fetchone() is not None


class ProductionHandler(WSGIRequestHandler):
    """Keep credentials and bodies out of the journal; Nginx logs the request."""

    server_version = "StarfieldAPI"
    sys_version = ""
    # Same 15-second body deadline as the legacy service: a client that stalls
    # mid-request gets 408 instead of pinning a worker thread forever.
    timeout = 15

    def log_message(self, *_args):
        pass


def main(argv=None):
    parser = argparse.ArgumentParser(description="Starfield Django API")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=8091, type=int)
    parser.add_argument("--database", default=None,
                        help="SQLite file (default: the STARFIELD_DATABASE variable)")
    parser.add_argument("--origin", default=None,
                        help="Public origin (default: %s, or the loopback origin in dev)"
                             % DEFAULT_ORIGIN)
    parser.add_argument("--dev", action="store_true",
                        help="Insecure cookie and local static preview; loopback origin only")
    parser.add_argument("--migrate", action="store_true",
                        help="Apply pending migrations before serving")
    parser.add_argument("--tools", action="store_true",
                        help="Enable the read-only /tools panel (secure mode also "
                             "needs STARFIELD_TOOLS_TOKEN)")
    args = parser.parse_args(argv)

    # --dev is the local operator environment, so the panel is on by default
    # there; production must ask for it explicitly.
    if args.dev or args.tools:
        os.environ.setdefault("STARFIELD_TOOLS", "1")

    secure = not args.dev
    origin = args.origin or (
        "http://127.0.0.1:%d" % args.port if args.dev else DEFAULT_ORIGIN)
    check_host(args.host)
    check_origin(origin, secure)
    if args.database:
        os.environ["STARFIELD_DATABASE"] = str(pathlib.Path(args.database).resolve())

    import django
    django.setup()

    from django.conf import settings
    from django.core.management import call_command
    from django.db import connections

    from api.http import SITE

    database = settings.DATABASES["default"]["NAME"]
    if args.migrate:
        call_command("migrate", verbosity=1, interactive=False)
        connections.close_all()
    elif not applied(database):
        raise SystemExit(
            "database has no api.0001_initial schema: " + str(database) + "\n"
            "run `python manage.py migrate --fake-initial` once to adopt an "
            "existing database, or `python manage.py migrate` for a new one; "
            "or pass --migrate to do it here")

    SITE.configure(origin, secure)

    from wsgiref.simple_server import make_server

    from starfield.testing import ThreadingWSGIServer
    from starfield.wsgi import application

    server = make_server(args.host, args.port, application,
                         server_class=ThreadingWSGIServer,
                         handler_class=ProductionHandler)
    server.origin, server.secure = origin, secure

    def stop(*_args):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    print("Starfield listening at %s:%s origin=%s db=%s"
          % (args.host, server.server_port, origin, database),
          flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
