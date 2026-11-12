"""The threaded WSGI server the Django service runs on.

wsgiref is the only HTTP server in the standard library and this project adds
no dependencies, so the production entry point (starfield/serve.py) and the
contract tests (starfield/testing.py) both build on this module.  Keeping it
out of starfield/testing.py means production no longer imports test helpers.
"""
import json
import os
import socket
import socketserver
import threading
from http import HTTPStatus
from wsgiref.simple_server import ServerHandler, WSGIRequestHandler, WSGIServer

# The legacy service gave every connection 15 seconds to send its request body
# and answered 408 when it did not.  The request handler applies the same bound.
REQUEST_TIMEOUT = 15
# Legacy: worker_slots = BoundedSemaphore(4) refused the fifth concurrent
# request with 503 overloaded instead of accepting an unbounded thread.
WORKER_LIMIT = 4
# A refused socket is drained before it is closed (see refuse_overloaded); both
# bounds keep that drain trivial for a client that already sent its head.
REFUSE_DRAIN_TIMEOUT = 0.05
REFUSE_DRAIN_LIMIT = 65536


class StarfieldServerHandler(ServerHandler):
    """Match the legacy status line and closing behaviour.

    wsgiref defaults to HTTP/1.0 and answers without Server detail; the legacy
    handler used BaseHTTPRequestHandler with protocol_version "HTTP/1.1",
    server_version "StarfieldAPI" and "Connection: close" on every response.
    server_software is a module constant in wsgiref, so overriding
    WSGIRequestHandler.server_version alone has no effect on the wire.
    """

    server_software = "StarfieldAPI"
    http_version = "1.1"

    def cleanup_headers(self):
        super().cleanup_headers()
        # One response per connection, exactly like the legacy service; without
        # this an HTTP/1.1 client would reuse a socket the server is closing.
        if "Connection" not in self.headers:
            self.headers["Connection"] = "close"
        if self.request_handler is not None:
            self.request_handler.close_connection = True


class CountingInput:
    """Count how much of the request body the application actually read."""

    def __init__(self, stream):
        self.stream = stream
        self.consumed = 0

    def read(self, size=-1):
        data = self.stream.read(size)
        self.consumed += len(data)
        return data

    def readline(self, size=-1):
        data = self.stream.readline(size)
        self.consumed += len(data)
        return data

    def readlines(self, hint=-1):
        lines = self.stream.readlines(hint)
        self.consumed += sum(len(line) for line in lines)
        return lines

    def __iter__(self):
        return self

    def __next__(self):
        line = self.readline()
        if not line:
            raise StopIteration
        return line

    def __getattr__(self, name):
        return getattr(self.stream, name)


class StarfieldHandler(WSGIRequestHandler):
    """Request handler with the legacy timeout and quiet logging."""

    timeout = REQUEST_TIMEOUT
    server_version = "StarfieldAPI"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    # The legacy service used self.headers.get_all() and rejected a repeated
    # value (403 origin, 415 content type, 400 length) so a smuggled second
    # Origin/Content-Length cannot reach the application.  WSGI collapses
    # repeated headers into one environ value, so the count is recorded here.
    DUPLICATE_HEADERS = ("Origin", "Content-Type", "Content-Length", "Transfer-Encoding",
                         "Authorization")

    def get_environ(self):
        environ = super().get_environ()
        self.body = CountingInput(self.rfile)
        environ["wsgi.input"] = self.body
        duplicates = [name for name in self.DUPLICATE_HEADERS
                      if len(self.headers.get_all(name) or ()) > 1]
        if duplicates:
            environ["STARFIELD_DUPLICATE_HEADERS"] = tuple(duplicates)
        return environ

    def drain_body(self):
        """Consume the body bytes no view read before the socket is closed.

        A 405/400 answer that leaves the request body in the kernel buffer makes
        Windows reset the connection on close, and the client then reports
        ConnectionAbortedError instead of the answer the service sent.  The
        drain is bounded by Content-Length and uses a very short socket timeout
        so a client that stalls mid-body cannot hold the worker here.
        """
        length = self.headers.get("Content-Length")
        try:
            remaining = int(length) if length else 0
        except (TypeError, ValueError):
            return
        remaining -= getattr(self, "body", None).consumed if getattr(self, "body", None) else 0
        if remaining <= 0:
            return
        try:
            self.connection.settimeout(REFUSE_DRAIN_TIMEOUT)
        except OSError:
            return
        try:
            while remaining > 0:
                chunk = self.rfile.read(min(remaining, REFUSE_DRAIN_LIMIT))
                if not chunk:
                    return
                remaining -= len(chunk)
        except OSError:
            pass

    def log_message(self, *_args):
        # One line per request is noise for a service behind nginx; set
        # STARFIELD_LOG_ACCESS=1 when debugging a live deployment.
        if os.environ.get("STARFIELD_LOG_ACCESS") == "1":
            super().log_message(*_args)

    def handle(self):
        """Copy of wsgiref's handler with StarfieldServerHandler."""
        self.raw_requestline = self.rfile.readline(65537)
        if len(self.raw_requestline) > 65536:
            self.requestline = ""
            self.request_version = ""
            self.command = ""
            self.send_error(HTTPStatus.REQUEST_URI_TOO_LONG)
            return
        if not self.parse_request():
            return
        handler = StarfieldServerHandler(
            self.rfile, self.wfile, self.get_stderr(), self.get_environ(),
            multithread=True,
        )
        handler.request_handler = self
        try:
            handler.run(self.server.get_app())
        finally:
            self.drain_body()


# Kept so tests written against the earlier name keep working.
QuietHandler = StarfieldHandler


class ThreadingWSGIServer(socketserver.ThreadingMixIn, WSGIServer):
    """Threaded wsgiref server with the legacy concurrency gate.

    The gate is per process: one systemd unit runs one process, so this is the
    same limit the legacy service enforced.  A multi-process deployment would
    make it per worker; the README notes that.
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
