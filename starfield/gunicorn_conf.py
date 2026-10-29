"""gunicorn configuration: sized from the machine, not from one server.

The deployment host is not fixed yet, so everything scale-related is derived
from the machine gunicorn starts on, while every knob can still be pinned with
an environment variable:

    STARFIELD_BIND / STARFIELD_PORT     listen address (loopback behind Nginx)
    STARFIELD_WORKERS                   worker processes (default: CPU count, 2..4)
    STARFIELD_THREADS                   threads per worker (default: 4)
    STARFIELD_LOG_LEVEL                 error | warning | info | debug
    STARFIELD_REDIS_URL                 shared gates (see starfield/gate.py)

The worker class is gthread: a login is scrypt-bound, an upload is socket-bound
and a list is SQLite-bound, so a handful of threads per process keeps the box
busy without forking one process per CPU on a small VPS.  The heavy gate in
starfield/gate.py is what serialises the expensive writes, across processes.
"""
import os

from starfield import capacity

bind_host = os.environ.get("STARFIELD_BIND", "127.0.0.1")
bind_port = os.environ.get("STARFIELD_PORT", "8091")
bind = bind_host + ":" + bind_port

# One source of truth for the numbers the request gates also read, so the
# gate can never be smaller than the capacity gunicorn was told to run.
workers = capacity.workers()
threads = capacity.threads()
worker_class = "gthread"

timeout = 30
graceful_timeout = 15
keepalive = 5

# Recycle workers so a slow leak cannot grow forever, and log to journald.
max_requests = 2000
max_requests_jitter = 200

accesslog = "-"
errorlog = "-"
loglevel = os.environ.get("STARFIELD_LOG_LEVEL", "info")
# No cookies, no request body: the same fields the old service logged.
access_log_format = '%(h)s "%(r)s" %(s)s %(b)s %(M)sms'

# Nginx is the only client.  Trust its forwarded headers, nothing else.
forwarded_allow_ips = "127.0.0.1"

# Never preload: every worker opens its own SQLite connection lazily, and a
# forked connection is a file handle shared with the master.
preload_app = False


def on_starting(server):
    """Fail before forking if the database schema is behind api/models.py."""
    import django

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "starfield.settings")
    django.setup()
    from starfield.startup import assert_ready

    assert_ready()
