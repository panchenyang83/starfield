"""A real HTTP server for the contract tests.

The account suite in tests/test_accounts.py must not mock the transport, so it
drives Django's WSGI application through wsgiref on a loopback socket.  Each
call points the ORM at the requested database file and migrates it, mirroring
the legacy create_server(database, origin, port, secure) factory.

The server classes themselves live in starfield/server.py, which the
production entry point also imports.
"""
import pathlib

from django.conf import settings
from django.core.management import call_command
from django.db import connections
from wsgiref.simple_server import make_server

from api.http import SITE

from .server import (  # noqa: F401  (re-exported for the test suites)
    REFUSE_DRAIN_LIMIT,
    REFUSE_DRAIN_TIMEOUT,
    REQUEST_TIMEOUT,
    WORKER_LIMIT,
    QuietHandler,
    StarfieldHandler,
    ThreadingWSGIServer,
)
from .wsgi import application


def configure_database(database):
    """Point the ORM at a database file and migrate it.

    settings.DATABASES is shared process-wide, so a test that switches
    databases must migrate explicitly; nothing here is implicit on first query.
    """
    database = pathlib.Path(database)
    database.parent.mkdir(parents=True, exist_ok=True)
    settings.DATABASES["default"]["NAME"] = str(database)
    connections.close_all()
    call_command("migrate", verbosity=0, interactive=False)
    # The migration ran on this thread; leaving its connection open keeps the
    # database file locked on Windows after the test finishes.
    connections.close_all()


def create_server(database, origin="https://star.wmmath.xin", port=0, secure=True):
    configure_database(database)
    SITE.configure(origin, secure)
    server = make_server("127.0.0.1", port, application,
                         server_class=ThreadingWSGIServer, handler_class=QuietHandler)
    server.origin = origin
    server.secure = secure
    return server
