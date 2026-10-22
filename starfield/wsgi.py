"""WSGI entry point; the deployment serves this with gunicorn.

WSGIRequestHandler-based `starfield/serve.py` remains the dependency-free way
to run the same application on a loopback port; gunicorn is the production
transport once it is installed (see `starfield/gunicorn_conf.py`).
"""
import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "starfield.settings")

application = get_wsgi_application()

# The public origin decides Cookie names (__Host- prefix), CSRF tokens and the
# Origin check, so it must be configured before the first request.  Tests
# reconfigure it per server; the deployment sets STARFIELD_ORIGIN, or keeps the
# production default.
from starfield.startup import configure_site  # noqa: E402

ORIGIN, SECURE = configure_site()
