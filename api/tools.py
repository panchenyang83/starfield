"""A read-only operations panel rendered with Django templates, htmx and Alpine.

The panel is opt-in: it answers 404 unless STARFIELD_TOOLS=1, which
starfield/serve.py --dev sets.  In secure mode it additionally requires
STARFIELD_TOOLS_TOKEN, because the panel prints account and storage statistics
that the public /api contract never exposes.  Every query is read-only.
"""
import datetime
import hmac
import os
import pathlib
import time

from django.db import connection
from django.http import HttpResponse
from django.template.loader import render_to_string

from .http import SITE, error_response
from .security import APIError

ASSETS = pathlib.Path(__file__).resolve().parent / "tool_assets"
ASSET_NAMES = ("htmx.min.js", "alpine.min.js")
TABLES = ("users", "sessions", "nodes", "deleted_nodes", "rate_limits",
          "spaces", "space_files", "space_uploads", "file_gc", "django_migrations")
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; "
       "style-src 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'")


def enabled():
    if os.environ.get("STARFIELD_TOOLS") != "1":
        return False
    # A production deployment must opt in with a token as well: the panel is
    # for operators, not for the public Nginx location.
    return (not SITE.secure) or bool(os.environ.get("STARFIELD_TOOLS_TOKEN"))


def guard(request):
    if not enabled():
        raise APIError(404, "not_found", "没有找到这个页面。")
    if SITE.secure:
        token = os.environ.get("STARFIELD_TOOLS_TOKEN", "")
        supplied = request.META.get("HTTP_X_TOOLS_TOKEN") or request.GET.get("token") or ""
        if not hmac.compare_digest(supplied, token):
            raise APIError(403, "tools", "工具页访问令牌无效。")


def guarded(view):
    """Enablement and the operator token run before any view body.

    The check lives in the decorator, not in each view, so a new panel view
    cannot be added without the gate.
    """
    def wrapper(request, *args, **kwargs):
        try:
            guard(request)
            return view(request, *args, **kwargs)
        except APIError as error:
            return error_response(error)
    wrapper.__name__ = view.__name__
    return wrapper


def vendored(view):
    """The two library files hold no data, so they only need the opt-in flag.

    A browser cannot attach the operator header to a script tag, so requiring
    the token here would leave the panel without its scripts in secure mode.
    """
    def wrapper(request, *args, **kwargs):
        try:
            if not enabled():
                raise APIError(404, "not_found", "没有找到这个页面。")
            return view(request, *args, **kwargs)
        except APIError as error:
            return error_response(error)
    wrapper.__name__ = view.__name__
    return wrapper


def _stamp(value):
    if not value:
        return "—"
    # django_migrations.applied is a datetime; our own columns are unix seconds.
    if isinstance(value, datetime.datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(int(value)))


def _mask(name):
    return (name[:2] + "*" * max(1, len(name) - 2)) if name else ""


def _query(sql, parameters=()):
    with connection.cursor() as cursor:
        cursor.execute(sql, parameters)
        return cursor.fetchall()


def _tables():
    rows = []
    for name in TABLES:
        try:
            count = _query('SELECT COUNT(*) FROM "%s"' % name)[0][0]
        except Exception:  # noqa: BLE001 - a missing table must not break the panel
            count = None
        rows.append({"name": name, "count": count})
    return rows


def collect(query=""):
    database = connection.settings_dict["NAME"]
    path = pathlib.Path(database)
    try:
        size = path.stat().st_size
        size_text = "%.1f MiB" % (size / 1048576.0)
    except OSError:
        size_text = "—"
    try:
        journal = _query("PRAGMA journal_mode")[0][0]
    except Exception:  # noqa: BLE001
        journal = "—"
    now = int(time.time())
    tables = _tables()
    migrations = []
    try:
        migrations = [{"app": app, "name": name, "applied": _stamp(applied)}
                      for app, name, applied in _query(
                          "SELECT app, name, applied FROM django_migrations ORDER BY id DESC LIMIT 5")]
    except Exception:  # noqa: BLE001
        pass
    users = []
    try:
        users = [{"username": _mask(name), "created": _stamp(created)}
                 for name, created in _query(
                     "SELECT username, created_at FROM users ORDER BY created_at DESC LIMIT 8")]
    except Exception:  # noqa: BLE001
        pass
    nodes = []
    try:
        nodes = [{"id": node_id, "revision": revision, "size": size, "updated": _stamp(updated)}
                 for node_id, revision, updated, size in _query(
                     "SELECT node_id, revision, updated_at, length(data) FROM nodes "
                     "ORDER BY updated_at DESC LIMIT 8")]
    except Exception:  # noqa: BLE001
        pass
    def scalar(sql):
        try:
            return _query(sql)[0][0] or 0
        except Exception:  # noqa: BLE001
            return 0
    summary = {
        "users": scalar("SELECT COUNT(*) FROM users"),
        "sessions": scalar("SELECT COUNT(*) FROM sessions WHERE expires_at > %d" % now),
        "nodes": scalar("SELECT COUNT(*) FROM nodes"),
        "html": scalar("SELECT ROUND(COALESCE(SUM(length(data)), 0) / 1048576.0, 1) FROM nodes"),
        "spaces": scalar("SELECT COUNT(*) FROM spaces"),
        "files": scalar("SELECT COUNT(*) FROM space_files"),
        "file_bytes": scalar("SELECT ROUND(COALESCE(SUM(size), 0) / 1048576.0, 1) FROM space_files"),
        "uploads": scalar("SELECT COUNT(*) FROM space_uploads"),
        "rate_limits": scalar("SELECT COUNT(*) FROM rate_limits"),
        "gc": scalar("SELECT COUNT(*) FROM file_gc"),
    }
    needle = (query or "").strip().lower()
    if needle:
        tables = [row for row in tables if needle in row["name"].lower()]
        users = [row for row in users if needle in row["username"].lower()]
        nodes = [row for row in nodes if needle in row["id"].lower()]
        migrations = [row for row in migrations if needle in (row["app"] + " " + row["name"]).lower()]
    return {"db_path": str(database), "db_size": size_text, "journal": journal,
            "summary": summary, "tables": tables, "migrations": migrations,
            "users": users, "nodes": nodes, "query": query or "",
            "now": _stamp(now)}


def _html(content):
    response = HttpResponse(content, content_type="text/html; charset=utf-8")
    response["Cache-Control"] = "no-store"
    response["X-Content-Type-Options"] = "nosniff"
    response["Referrer-Policy"] = "no-referrer"
    response["X-Frame-Options"] = "DENY"
    response["Content-Security-Policy"] = CSP
    return response


@guarded
def index(request):
    return _html(render_to_string("tools/index.html", collect(request.GET.get("q", "")),
                                  request=request))


@guarded
def stats(request):
    return _html(render_to_string("tools/_stats.html", collect(request.GET.get("q", "")),
                                  request=request))


@vendored
def asset(request, name):
    if name not in ASSET_NAMES:
        raise APIError(404, "not_found", "没有找到这个页面。")
    target = ASSETS / name
    if not target.is_file():
        raise APIError(404, "not_found", "没有找到这个页面。")
    response = HttpResponse(target.read_bytes(), content_type="text/javascript; charset=utf-8")
    response["Cache-Control"] = "max-age=300"
    return response