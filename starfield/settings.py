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

# SecurityHeaders is outermost so the 503 written by the gate still carries the
# contract headers; the gate itself only acts when the slots live in Redis.
MIDDLEWARE = [
    "api.middleware.SecurityHeadersMiddleware",
    # Between the header layer and the slot gate: a refused request still gets
    # its line, and the headers still wrap the gate's own 503.
    "api.request_log.RequestLogMiddleware",
    "api.middleware.GateMiddleware",
]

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
                "django.request": {"handlers": ["stderr"], "level": "CRITICAL"},
                # One JSON line per request (api/request_log.py); journald
                # picks it up, and 5xx lines arrive at ERROR.
                "starfield.access": {"handlers": ["stderr"], "level": "INFO"}},
}

from django.db.backends.signals import connection_created

# NORMAL is the usual WAL setting: commits skip the per-transaction fsync, so a
# power cut can lose the last transactions but never corrupts the file.  Set
# STARFIELD_SQLITE_SYNCHRONOUS=FULL to pay the fsync on every commit again.
_SYNCHRONOUS = os.environ.get("STARFIELD_SQLITE_SYNCHRONOUS", "NORMAL").upper()
if _SYNCHRONOUS not in ("OFF", "NORMAL", "FULL", "EXTRA"):
    _SYNCHRONOUS = "NORMAL"


def _configure_sqlite(sender, connection, **kwargs):
    """Apply the journal and cache pragmas the legacy service relied on.

    WAL plus synchronous=NORMAL keeps the old durability/throughput balance: a
    crash can lose the last transactions, never the database.  The caches and
    the busy timeout are per connection, so they are re-applied on every new
    connection; mmap_size turns reads of the hot tables into memory lookups.
    """
    if connection.vendor != "sqlite":
        return
    statements = (
        "PRAGMA journal_mode=WAL",
        "PRAGMA synchronous=" + _SYNCHRONOUS,
        "PRAGMA busy_timeout=5000",
        "PRAGMA cache_size=-32000",
        "PRAGMA temp_store=MEMORY",
        "PRAGMA mmap_size=268435456",
        "PRAGMA wal_autocheckpoint=2000",
    )
    with connection.cursor() as cursor:
        for statement in statements:
            cursor.execute(statement)


connection_created.connect(_configure_sqlite)
