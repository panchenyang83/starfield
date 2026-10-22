"""Root URL configuration: the public contract is /api/..., plus a JSON fallback.

Django's own 404 page is HTML; the legacy service answered unknown targets with
the JSON envelope, so non-API paths end in api.views.fallback.
"""
from django.urls import include, path

from api import views

urlpatterns = [
    path("api/", include("api.urls")),
    # The opt-in operations panel; it answers 404 unless STARFIELD_TOOLS=1.
    path("tools", include("api.tool_urls")),
    path("tools/", include("api.tool_urls")),
    path("<path:path>", views.fallback, name="fallback"),
    path("", views.fallback, name="root"),
]
