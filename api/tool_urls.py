"""URLs for the opt-in operations panel (see api/tools.py)."""
from django.urls import path

from . import tools

urlpatterns = [
    path("", tools.index, name="tools"),
    path("stats/", tools.stats, name="tools-stats"),
    path("assets/<str:name>", tools.asset, name="tools-asset"),
]