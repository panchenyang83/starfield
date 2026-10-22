"""Root URL configuration: the public contract is /api/..., plus a JSON fallback.

Django's own 404 page is HTML; the legacy service answered unknown targets with
the JSON envelope, so non-API paths end in api.views.fallback.
"""
from django.urls import include, path

from api import views

urlpatterns = [
    path("api/", include("api.urls")),
    path("<path:path>", views.fallback, name="fallback"),
    path("", views.fallback, name="root"),
]
