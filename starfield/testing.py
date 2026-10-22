"""A real HTTP server for the contract tests.

The account suite in tests/test_accounts.py must not mock the transport, so it
drives Django's WSGI application through wsgiref on a loopback socket.  Each
call points the ORM at the requested database file and migrates it, mirroring
the legacy create_server(database, origin, port, secure) factory.
"""
import json
import pathlib
import socket
import socketserver
import threading
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

from django.conf import settings
from django.core.management import call_command
from django.db import connections

from api.http import SITE

from .wsgi import application

# The legacy service gave every connection 15 seconds to send its body and
# answered 408 when it did not; wsgiref uses this attribute the same way.
REQUEST_TIMEOUT = 15
# Legacy: worker_slots = BoundedSemaphore(4) refused the fifth concurrent
# request with 503 overloaded instead of accepting an unbounded thread.
WORKER_LIMIT = 4
# A refused socket must be drained before it is closed (see refuse_overloaded);
# both bounds keep that drain trivial for a client that already sent its head.
REFUSE_DRAIN_TIMEOUT = 0.05
REFUSE_DRAIN_LIMIT = 65536


class QuietHandler(WSGIRequestHandler):
    """Contract tests are noisy enough without one log line per request."""

    timeout = REQUEST_TIMEOUT

    def log_message(self, *_args):
        pass


class ThreadingWSGIServer(socketserver.ThreadingMixIn, WSGIServer):
    """Threaded wsgiref server with the legacy concurrency gate.

    The gate is per process: one systemd unit runs one process, so this is the
    same limit the legacy service enforced.  A future multi-process deployment
    would make it per worker; the README notes that.
    """

    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 32

    def __init__(self, *args, **kwargs):
        self.worker_slots = threading.BoundedSemaphore(WORKER_LIMIT)
        super().__init__(*args, **kwargs)

    def process_request(self, request, client_address):
        if not self.worker_slots.acquire(blocking=False):
            self.refuse_overloaded(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.worker_slots.release()
            raise

    def refuse_overloaded(self, request):
        """Answer 503 without letting the close turn into a reset.

        Closing a socket that still holds unread request bytes makes Windows
        send a TCP reset, and the client then raises ConnectionAbortedError
        instead of reading the 503.  The drain below is bounded and uses a tiny
        timeout so a refused request is never queued behind a slow client.
        """
        try:
            body = json.dumps({"error": "服务繁忙，请稍后再试。", "code": "overloaded"},
                              ensure_ascii=False).encode("utf-8")
            request.sendall(b"HTTP/1.1 503 Service Unavailable\r\n"
                            b"Content-Type: application/json; charset=utf-8\r\n"
                            b"Connection: close\r\nRetry-After: 3\r\n"
                            b"Content-Length: " + str(len(body)).encode("ascii") +
                            b"\r\n\r\n" + body)
            request.shutdown(socket.SHUT_WR)
            request.settimeout(REFUSE_DRAIN_TIMEOUT)
            drained = 0
            while drained < REFUSE_DRAIN_LIMIT:
                chunk = request.recv(4096)
                if not chunk:
                    break
                drained += len(chunk)
        except OSError:
            pass
        finally:
            self.shutdown_request(request)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.worker_slots.release()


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