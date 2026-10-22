"""Root URL configuration.  The public contract is exactly /api/..."""
from django.urls import include, path

urlpatterns = [
    path("api/", include("api.urls")),
]
