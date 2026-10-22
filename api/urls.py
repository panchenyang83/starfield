from django.urls import path

from . import views

urlpatterns = [
    path("", views.api, name="api-root"),
    path("<path:path>", views.api, name="api"),
]
