"""ASGI entry point (unused by the Nginx deployment, kept for tooling)."""
import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "starfield.settings")

application = get_asgi_application()
