"""WSGI entry point; the deployment serves this with gunicorn."""
import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "starfield.settings")

application = get_wsgi_application()
