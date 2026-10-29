"""Response headers that the API contract requires on every response.

The views set these themselves where the answer is not JSON (file downloads,
the static preview, the operator panel), so the middleware only fills in what
is missing instead of overwriting a view's own cache policy.
"""
from starfield import gate
from .http import json_response


#: Liveness and readiness probes are what decides whether the box is healthy;
#: they must never queue behind a burst of user traffic, and the uptime timer
#: runs one every minute.
PROBES = ("/api/health", "/api/readyz")


class GateMiddleware:
    """The worker slot, shared by every gunicorn worker.

    `starfield/serve.py` caps its own threads, but gunicorn runs several
    processes; with Redis configured the slot count is global and sized from
    the deployment (starfield/capacity.py), without it this middleware stays
    out of the way because a single process is already capped by the server
    class.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path in PROBES or not gate.redis_configured():
            return self.get_response(request)
        handle = gate.WORKER.acquire(timeout=0)
        if handle is None:
            # Same body and headers the legacy server wrote before dropping the
            # connection; the client retries after three seconds.
            return json_response(
                503,
                {"error": "服务繁忙，请稍后再试。", "code": "overloaded"},
                headers={"Retry-After": "3"},
            )
        try:
            return self.get_response(request)
        finally:
            gate.WORKER.release(handle)


class SecurityHeadersMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if "Cache-Control" not in response.headers:
            response.headers["Cache-Control"] = "no-store"
        if "X-Content-Type-Options" not in response.headers:
            response.headers["X-Content-Type-Options"] = "nosniff"
        # wsgiref only computes Content-Length when the application returns a
        # list, and Django returns an iterator, so JSON answers went out with no
        # length while the legacy service always sent one.  Streaming bodies
        # (file downloads, FileResponse) already carry their own length.
        if (not response.streaming and response.status_code not in (204, 304)
                and "Content-Length" not in response.headers
                and hasattr(response, "content")):
            response.headers["Content-Length"] = str(len(response.content))
        return response
