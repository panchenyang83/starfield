"""URL patterns below /api/ (paths intentionally have no trailing slash)."""
from django.urls import path

from . import views

urlpatterns = [
    path("health", views.health),
]
