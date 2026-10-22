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
        return response
