"""Response headers that the API contract requires on every response.

The views set these themselves where the answer is not JSON (file downloads,
the static preview, the operator panel), so the middleware only fills in what
is missing instead of overwriting a view's own cache policy.
"""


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
