"""Django settings for the Starfield API.

The API keeps the contracts of the legacy backend/ service: loopback bind,
exact Origin checking, a custom X-CSRF-Token header, hashed session tokens and
SQLite with explicit transactions.  Django's session, auth, admin, messages and
staticfiles apps are therefore not installed; the tables are managed by
api.models with db_table names identical to the existing database so that
"manage.py migrate --fake-initial" adopts a live database without moving rows.
"""
import os
import pathlib

from starfield.secret_key import load as load_secret_key

BASE_DIR = pathlib.Path(__file__).resolve().parents[1]

# The API signs nothing with Django (sessions and CSRF live in api.http and
# api.views), but a hard-coded default would become a real vulnerability the
# day a later feature starts using django.core.signing.  The loader reads
# STARFIELD_DJANGO_SECRET, otherwise a generated 0600 file under var/, and
# never returns a publicly known value.
SECRET_KEY = load_secret_key(BASE_DIR)

DEBUG = False

# Nginx forwards the public host.  Host headers are not the security boundary
# here: every state-changing request is checked against the configured Origin
# (api.http.read_body) plus the X-CSRF-Token header, and the service only binds
# a loopback address behind the proxy.
ALLOWED_HOSTS = ["*"]

INSTALLED_APPS = ["api.apps.ApiConfig"]

# Only the opt-in /tools panel renders templates; the public API is JSON.
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [str(BASE_DIR / "templates")],
    "APP_DIRS": False,
    "OPTIONS": {"autoescape": True},
}]

MIDDLEWARE = ["api.middleware.SecurityHeadersMiddleware"]

ROOT_URLCONF = "starfield.urls"
WSGI_APPLICATION = "starfield.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.environ.get("STARFIELD_DATABASE", str(BASE_DIR / "var" / "starfield.sqlite3")),
        # IMMEDIATE takes the write lock at BEGIN, which is what makes the
        # revision check in save_node race-free across threads and workers.
        "OPTIONS": {"timeout": 5, "transaction_mode": "IMMEDIATE"},
    }
}

# The deployment keeps SQLite under var/; both the legacy service and Nginx
# expect that directory to exist, so create it before the first connection.
_database = DATABASES["default"]["NAME"]
if _database != ":memory:":
    pathlib.Path(_database).parent.mkdir(parents=True, exist_ok=True)

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# The API serves exact paths such as /api/health; never issue redirects.
APPEND_SLASH = False
USE_TZ = False

# Request bodies are parsed by the API itself.  These limits only stop Django
# from buffering more than the 12 MiB request cap.
DATA_UPLOAD_MAX_MEMORY_SIZE = 12 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 12 * 1024 * 1024

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"stderr": {"class": "logging.StreamHandler"}},
    # The API answers 5xx itself and logs the internal case; Django's own
    # "Service Unavailable" line for every 503 would only add noise.
    "loggers": {"django": {"handlers": ["stderr"], "level": "ERROR"},
                "django.request": {"handlers": ["stderr"], "level": "CRITICAL"}},
}

from django.db.backends.signals import connection_created


def _configure_sqlite(sender, connection, **kwargs):
    """Keep the WAL journal used by the legacy service."""
    if connection.vendor != "sqlite":
        return
    with connection.cursor() as cursor:
        cursor.execute("PRAGMA journal_mode=WAL")


connection_created.connect(_configure_sqlite)
