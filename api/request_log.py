"""One structured line per request, so a production incident has a trail.

The legacy service logged nothing, which meant a 500 in the field left no
evidence beyond the client's screenshot.  Every answer now carries
X-Request-Id and emits a single JSON line to stderr (journald captures it).

Privacy rules, matching the old server's comments: the query string, cookies,
request bodies and exception tracebacks never appear here.  The path is enough
to identify the endpoint; the request id links the line to the client's report.
Set STARFIELD_ACCESS_LOG=0 to turn it off.
"""
import json
import logging
import os
import secrets
import time

log = logging.getLogger("starfield.access")

# Absent means on: a deployment that says nothing still gets a trail.
_OFF = {"0", "off", "false", "no"}


def enabled():
    return os.environ.get("STARFIELD_ACCESS_LOG", "1").strip().lower() not in _OFF


class RequestLogMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not enabled():
            return self.get_response(request)
        request_id = secrets.token_hex(4)
        started = time.monotonic()
        response = None
        try:
            response = self.get_response(request)
            return response
        finally:
            elapsed = int(round((time.monotonic() - started) * 1000))
            status = getattr(response, "status_code", 500)
            if response is not None and "X-Request-Id" not in response.headers:
                response.headers["X-Request-Id"] = request_id
            record = {
                "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "req": request_id,
                "method": request.method,
                # request.path never includes ?query, so a tools token or a
                # password reset link cannot leak through the log.
                "path": request.path,
                "status": status,
                "ms": elapsed,
            }
            log.log(logging.ERROR if status >= 500 else logging.INFO,
                    json.dumps(record, ensure_ascii=False, separators=(",", ":")))
